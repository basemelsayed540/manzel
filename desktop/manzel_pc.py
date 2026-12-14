# -*- coding: utf-8 -*-
"""منزّل للكمبيوتر (Windows).
نفس واجهة التطبيق تماماً (من مجلد www) داخل نافذة تطبيق، وكل المعالجة على جهازك:
yt-dlp لتنزيل الروابط العامة + ffmpeg للقص والتحويل والتركيب. بدون سيرفر خارجي.
للاستخدام الشخصي على محتوى عام أو تملكه. لا يتجاوز أي حماية أو DRM."""
import base64
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# في وضع النافذة (بدون كونسول) تكون stdout/stderr فارغة وتكسر بعض المكتبات
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

import yt_dlp  # noqa: E402

try:
    import build_info  # يُولَّد أثناء البناء (رقم الإصدار)
    APP_CODE, APP_VERSION = int(build_info.CODE), str(build_info.NAME)
except Exception:  # تشغيل من المصدر
    APP_CODE, APP_VERSION = 0, "dev"
REPO = "basemelsayed540/manzel"
BROWSER = [None]
PORT = 47821
NOWIN = 0x08000000 if os.name == "nt" else 0
IMG_EXT = {"jpg", "jpeg", "png", "webp", "bmp", "gif", "heic"}
AUD_EXT = {"mp3", "m4a", "aac", "wav", "flac", "ogg", "opus", "wma"}
VID_EXT = {"mp4", "mkv", "mov", "avi", "webm", "m4v", "3gp", "flv", "wmv", "ts", "mpg", "mpeg"}


# ------------------------------------------------------------------ أدوات
def resource_dir():
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def web_root():
    for p in (os.path.join(resource_dir(), "www"), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "www")):
        if os.path.isfile(os.path.join(p, "index.html")):
            return os.path.abspath(p)
    raise RuntimeError("www not found")


def ffbin():
    p = os.path.join(resource_dir(), "ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    return p if os.path.exists(p) else (shutil.which("ffmpeg") or "ffmpeg")


def data_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    d = os.path.join(base, "Manzel")
    os.makedirs(d, exist_ok=True)
    return d


def out_dir(audio):
    home = os.path.expanduser("~")
    sub = "Music" if audio else "Videos"
    base = os.path.join(home, sub)
    if not os.path.isdir(base):
        base = home
    d = os.path.join(base, "Manzel")
    os.makedirs(d, exist_ok=True)
    return d


def safe_name(n):
    n = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", n or "").strip(" .")
    return n[:120]


def unique_path(folder, base, ext):
    p = os.path.join(folder, base + "." + ext)
    i = 2
    while os.path.exists(p):
        p = os.path.join(folder, "%s (%d).%s" % (base, i, ext))
        i += 1
    return p


def ext_of(path):
    return os.path.splitext(path)[1].lstrip(".").lower()


class Err(Exception):
    def __init__(self, code, message, detail=""):
        super().__init__(message)
        self.code, self.message, self.detail = code, message, detail


def classify(msg):
    low = (msg or "").lower()
    if "drm" in low:
        return Err("drm", "هذا المحتوى محمي بـ DRM ولا يمكن تحميله.", msg)
    if "private" in low or "log in" in low or "login" in low or "sign in" in low and "bot" not in low or "cookies" in low or "not granting access" in low:
        return Err("private", "الفيديو خاص أو يحتاج تسجيل دخول. البرنامج يحمّل الروابط العامة فقط.", msg)
    if "unsupported url" in low or "not a valid url" in low:
        return Err("unsupported", "الرابط غير مدعوم أو غير صحيح. تأكد أنه رابط فيديو عام.", msg)
    if "urlopen" in low or "timed out" in low or "connection" in low or "network" in low or "getaddrinfo" in low:
        return Err("network", "مشكلة في الاتصال بالإنترنت. تأكد من الشبكة وأعد المحاولة.", msg)
    if "unavailable" in low or "removed" in low or "does not exist" in low or "not available" in low:
        return Err("unavailable", "الفيديو غير متاح أو تم حذفه.", msg)
    if "unable to extract" in low or "sign in to confirm" in low or "empty media" in low:
        return Err("extractor", "الموقع غيّر طريقة العرض. حمّل أحدث نسخة من البرنامج ثم أعد المحاولة.", msg)
    return Err("unknown", "تعذّر إتمام العملية. تأكد من الرابط والاتصال.", msg)


# ------------------------------------------------------------------ الأحداث للواجهة
EVENTS = []
SEQ = 0
COND = threading.Condition()
CANCEL = {}
SEM = threading.Semaphore(3)
ALLOWED = set()  # ملفات اختارها المستخدم (للمعاينة في المحرر)
LAST_PING = [time.time()]


def emit(ev, data):
    global SEQ
    with COND:
        SEQ += 1
        EVENTS.append((SEQ, ev, data))
        del EVENTS[:-3000]
        COND.notify_all()


def fail_event(jid, e):
    if not isinstance(e, Err):
        e = classify(str(e))
    emit("failed", {"id": jid, "code": e.code, "message": e.message, "detail": (e.detail or "")[-300:]})


# ------------------------------------------------------------------ ffmpeg
def run_ffmpeg(jid, args, length, stage="processing"):
    """يشغّل ffmpeg ويبث التقدم. يرفع Err عند الفشل."""
    ev = CANCEL.setdefault(jid, threading.Event())
    cmd = [ffbin(), "-hide_banner", "-nostdin", "-progress", "pipe:1", "-nostats"] + args
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NOWIN)
    tail = []
    last = 0
    for raw in iter(p.stdout.readline, b""):
        if ev.is_set():
            p.kill()
            break
        line = raw.decode("utf-8", "replace").strip()
        tail.append(line)
        del tail[:-25]
        if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            try:
                t = int(line.split("=", 1)[1]) / 1e6
            except ValueError:
                continue
            if length > 0 and time.time() - last > 0.4:
                last = time.time()
                emit("progress", {"id": jid, "percent": max(0, min(99, t / length * 100)), "speed": "", "eta": -1, "stage": stage})
    p.wait()
    if ev.is_set():
        raise Err("cancelled", "تم الإلغاء")
    if p.returncode != 0:
        t = "\n".join(tail)
        if "matches no streams" in t:
            raise Err("noaudio", "هذا الفيديو لا يحتوي على صوت.", t)
        raise Err("convert", "تعذّرت معالجة الملف. ربما صيغته غير مدعومة.", t)


def probe(path):
    """مدة + وجود صوت/فيديو عبر ffmpeg -i (لا يوجد ffprobe)."""
    try:
        r = subprocess.run([ffbin(), "-hide_banner", "-i", path], capture_output=True, creationflags=NOWIN, timeout=30)
        t = (r.stderr or b"").decode("utf-8", "replace")
    except Exception:
        return {"duration": 0.0, "audio": False, "video": False}
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", t)
    dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0
    return {"duration": dur, "audio": bool(re.search(r"Stream #.*Audio:", t)), "video": bool(re.search(r"Stream #.*Video:", t))}


def thumb_of(path, at):
    try:
        args = [ffbin(), "-hide_banner", "-loglevel", "error"]
        if at > 0:
            args += ["-ss", "%.2f" % at]
        args += ["-i", path, "-frames:v", "1", "-vf", "scale=240:-2", "-f", "mjpeg", "-q:v", "5", "pipe:1"]
        r = subprocess.run(args, capture_output=True, creationflags=NOWIN, timeout=30)
        if r.stdout:
            return "data:image/jpeg;base64," + base64.b64encode(r.stdout).decode()
    except Exception:
        pass
    return ""


def describe(path):
    ext = ext_of(path)
    name = os.path.basename(path)
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    ALLOWED.add(os.path.abspath(path))
    if ext in IMG_EXT:
        return {"uri": path, "name": name, "size": size, "duration": 0.0, "thumb": thumb_of(path, 0), "type": "image"}
    pr = probe(path)
    typ = "audio" if (ext in AUD_EXT or (pr["audio"] and not pr["video"])) else "video"
    th = thumb_of(path, 1.0 if pr["duration"] > 2 else 0) if typ == "video" else ""
    return {"uri": path, "name": name, "size": size, "duration": pr["duration"], "thumb": th, "type": typ}


# ------------------------------------------------------------------ الطرق (نفس واجهة تطبيق الهاتف)
def m_appInfo(a):
    return {"engineVersion": yt_dlp.version.__version__, "appVersionName": APP_VERSION, "appVersionCode": APP_CODE,
            "sdk": 0, "updaterConfigured": bool(getattr(sys, "frozen", False))}


def m_getActive(a):
    return {"active": [], "finished": []}


def m_ensurePermissions(a):
    return {"granted": True}


def m_clearWebCache(a):
    return {}


def m_loginStatus(a):
    return {"instagram": False, "facebook": False}


def m_logout(a):
    return {}


def fetch_remote():
    url = "https://github.com/%s/releases/download/latest-desktop/version.json?t=%d" % (REPO, int(time.time()))
    with urllib.request.urlopen(url, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def m_checkAppUpdate(a):
    o = {"currentCode": APP_CODE, "currentName": APP_VERSION, "configured": bool(getattr(sys, "frozen", False))}
    if not o["configured"]:
        o["available"] = False
        return o
    try:
        r = fetch_remote()
        o.update({"available": int(r["versionCode"]) > APP_CODE, "versionCode": int(r["versionCode"]),
                  "versionName": r.get("versionName", ""), "notes": r.get("notes", "")})
    except Exception:
        o.update({"available": False, "error": True})
    return o


def m_downloadAndInstallApk(a):
    if not getattr(sys, "frozen", False):
        raise Err("update", "التحديث التلقائي يعمل في نسخة exe فقط.")
    try:
        r = fetch_remote()
    except Exception:
        raise Err("network", "تعذّر الوصول لمعلومات التحديث. تأكد من الاتصال بالإنترنت.")
    if int(r["versionCode"]) <= APP_CODE:
        return {"status": "uptodate"}
    exe = sys.executable
    new, old = exe + ".new", exe + ".old"
    url = "https://github.com/%s/releases/download/latest-desktop/Manzel-PC.exe" % REPO
    try:
        with urllib.request.urlopen(url, timeout=30) as resp, open(new, "wb") as f:
            total = int(resp.headers.get("Content-Length") or 0)
            got, last = 0, 0
            while True:
                chunk = resp.read(262144)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if total and time.time() - last > 0.3:
                    last = time.time()
                    emit("apkProgress", {"percent": got * 100.0 / total})
        with open(new, "rb") as f:
            ok = f.read(2) == b"MZ"
        if not ok or os.path.getsize(new) < 10_000_000:
            raise OSError("bad file")
    except Exception:
        try:
            os.remove(new)
        except OSError:
            pass
        raise Err("network", "تعذّر تحميل التحديث. تأكد من الاتصال بالإنترنت وأعد المحاولة.")
    try:
        if os.path.exists(old):
            os.remove(old)
        os.replace(exe, old)  # ويندوز يسمح بإعادة تسمية الملف أثناء تشغيله
        os.replace(new, exe)
    except Exception:
        try:
            if os.path.exists(old) and not os.path.exists(exe):
                os.replace(old, exe)
        except Exception:
            pass
        raise Err("update", "تعذّر استبدال البرنامج. أغلقه وحمّل النسخة الجديدة من صفحة التنزيل.")
    emit("apkProgress", {"percent": 100})

    def relaunch():
        time.sleep(1.2)
        try:
            subprocess.Popen('cmd /c ping -n 3 127.0.0.1 >nul & start "" "%s"' % exe, shell=True, creationflags=NOWIN)
            if BROWSER[0] is not None:
                BROWSER[0].terminate()
        except Exception:
            pass
        time.sleep(0.5)
        os._exit(0)
    threading.Thread(target=relaunch, daemon=True).start()
    return {"status": "installing"}


def m_updateEngine(a):
    return {"status": "uptodate", "version": yt_dlp.version.__version__}


def unsupported(msg):
    def f(a):
        raise Err("unimplemented", msg)
    return f


def m_analyze(a):
    url = a.get("url", "")
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "skip_download": True, "socket_timeout": 25}
    if a.get("referer"):
        opts["http_headers"] = {"Referer": a["referer"]}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:  # noqa
        raise classify(str(e))
    if info.get("_type") == "playlist" and info.get("entries"):
        info = next((x for x in info["entries"] if x), info)
    heights = [f.get("height") or 0 for f in (info.get("formats") or []) if (f.get("vcodec") or "none") != "none"]
    maxh = max(heights) if heights else 0
    q = [{"id": "best", "label": "أعلى جودة", "detail": ("%dp" % maxh) if maxh else "", "fid": "bv*+ba/b", "recode": False, "size": 0}]
    for h in (1080, 720, 480):
        if not maxh or h <= maxh:
            q.append({"id": str(h), "label": str(h), "detail": "%dp" % h,
                      "fid": "bv*[height<=%d]+ba/b[height<=%d]/b" % (h, h), "recode": False, "size": 0})
    q.append({"id": "audio", "label": "صوت فقط MP3", "detail": "", "fid": "audio", "recode": False, "size": 0})
    prev, best = "", -100000
    for f in info.get("formats") or []:
        u = f.get("url") or ""
        if not u or f.get("protocol") not in ("https", "http"):
            continue
        if (f.get("vcodec") or "none") == "none" or (f.get("acodec") or "none") == "none":
            continue
        ext = (f.get("ext") or "").lower()
        if ext not in ("mp4", "webm", "m4v"):
            continue
        h = f.get("height") or 0
        sc = (1000 + h if 0 < h <= 480 else 1000 - h) + (5 if ext == "mp4" else 0)
        if sc > best:
            best, prev = sc, u
    if not prev and not info.get("formats"):
        u = info.get("url") or ""
        if u.startswith("http") and ".m3u8" not in u:
            prev = u
    return {"title": info.get("title") or "فيديو", "thumbnail": info.get("thumbnail") or "", "previewUrl": prev,
            "duration": info.get("duration") or 0, "uploader": info.get("uploader") or info.get("channel") or "",
            "extractor": info.get("extractor_key") or "", "qualities": q}


def m_download(a):
    jid = a["id"]
    CANCEL[jid] = threading.Event()
    threading.Thread(target=run_download, args=(a,), daemon=True).start()
    return {"queued": True}


def run_download(a):
    jid, url = a["id"], a["url"]
    ev = CANCEL[jid]
    audio = a.get("quality") == "audio" or a.get("formatId") == "audio"
    with SEM:
        if ev.is_set():
            return fail_event(jid, Err("cancelled", "تم الإلغاء"))
        emit("started", {"id": jid})
        try:
            folder = out_dir(audio)
            title = safe_name(a.get("title") or "")
            tmpl = (title if title else "%(title).120B") + ".%(ext)s"
            sinfo = {}

            def hook(d):
                if ev.is_set():
                    raise Err("cancelled", "تم الإلغاء")
                if d.get("status") == "downloading":
                    tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    pct = d.get("downloaded_bytes", 0) / tot * 100 if tot else 0
                    sp = d.get("speed")
                    emit("progress", {"id": jid, "percent": min(pct, 99), "eta": d.get("eta") if d.get("eta") is not None else -1,
                                      "speed": ("%.1fMiB/s" % (sp / 1048576)) if sp else "", "stage": "downloading"})
                elif d.get("status") == "finished":
                    emit("progress", {"id": jid, "percent": 99, "speed": "", "eta": 0, "stage": "audio" if audio else "merging"})

            class Quiet:
                def debug(self, m): pass
                def info(self, m): pass
                def warning(self, m): pass
                def error(self, m): sinfo["err"] = m

            opts = {
                "format": "bestaudio/best" if audio else a.get("formatId") or "bv*+ba/b",
                "format_sort": ["res", "vcodec:h264", "acodec:m4a"],
                "outtmpl": os.path.join(folder, tmpl),
                "noplaylist": True, "quiet": True, "no_warnings": True, "noprogress": True,
                "progress_hooks": [hook], "logger": Quiet(), "windowsfilenames": True,
                "retries": 5, "fragment_retries": 5, "socket_timeout": 30,
                "ffmpeg_location": os.path.dirname(ffbin()) if os.path.isabs(ffbin()) else None,
            }
            if audio:
                opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]
            else:
                opts["merge_output_format"] = "mp4"
            if a.get("referer"):
                opts["http_headers"] = {"Referer": a["referer"]}
            st, en = a.get("start") or -1, a.get("end") or -1
            if en and en > 0:
                opts["download_ranges"] = yt_dlp.utils.download_range_func(None, [(max(st, 0), en)])
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                path = ""
                try:
                    path = info["requested_downloads"][0]["filepath"]
                except Exception:
                    path = ydl.prepare_filename(info)
                    if audio:
                        path = os.path.splitext(path)[0] + ".mp3"
            if audio and not os.path.exists(path):
                path = os.path.splitext(path)[0] + ".mp3"
            if not os.path.exists(path):
                raise Err("unknown", "اكتمل التحميل لكن تعذّر العثور على الملف.")
            emit("progress", {"id": jid, "percent": 100, "speed": "", "eta": 0, "stage": "saving"})
            ALLOWED.add(os.path.abspath(path))
            emit("done", {"id": jid, "uri": path, "name": os.path.basename(path), "size": os.path.getsize(path),
                          "mime": "audio/mpeg" if audio else "video/mp4", "folder": os.path.dirname(path), "friendly": True})
        except Err as e:
            fail_event(jid, e)
        except Exception as e:  # noqa
            if ev.is_set():
                fail_event(jid, Err("cancelled", "تم الإلغاء"))
            else:
                fail_event(jid, classify(str(e)))
        finally:
            CANCEL.pop(jid, None)


def m_cancel(a):
    ev = CANCEL.get(a.get("id"))
    if ev:
        ev.set()
    return {}


def m_pickVideos(a):
    kind = a.get("kind", "video")
    multiple = a.get("multiple", True)
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    vids = "*." + " *.".join(sorted(VID_EXT))
    imgs = "*." + " *.".join(sorted(IMG_EXT))
    auds = "*." + " *.".join(sorted(AUD_EXT))
    if kind == "audio":
        types = [("ملفات صوت", auds), ("كل الملفات", "*.*")]
    elif kind == "visual":
        types = [("فيديو وصور", vids + " " + imgs), ("كل الملفات", "*.*")]
    else:
        types = [("فيديو", vids), ("كل الملفات", "*.*")]
    try:
        if multiple:
            paths = list(filedialog.askopenfilenames(parent=root, title="اختر الملفات", filetypes=types))
        else:
            p = filedialog.askopenfilename(parent=root, title="اختر ملفاً", filetypes=types)
            paths = [p] if p else []
    finally:
        root.destroy()
    if not paths:
        raise Err("cancelled", "لم يتم اختيار ملف.")
    return {"files": [describe(p) for p in paths]}


def result_event(jid, path, audio):
    ALLOWED.add(os.path.abspath(path))
    emit("done", {"id": jid, "uri": path, "name": os.path.basename(path), "size": os.path.getsize(path),
                  "mime": "audio/mpeg" if audio else "video/mp4", "folder": os.path.dirname(path), "friendly": True})


def thread_job(fn):
    def wrap(a):
        jid = a["id"]
        CANCEL[jid] = threading.Event()

        def run():
            with SEM:
                emit("started", {"id": jid})
                try:
                    fn(a, jid)
                except Err as e:
                    fail_event(jid, e)
                except Exception as e:  # noqa
                    fail_event(jid, Err("convert", "تعذّرت المعالجة.", str(e)))
                finally:
                    CANCEL.pop(jid, None)
        threading.Thread(target=run, daemon=True).start()
        return {"queued": True}
    return wrap


def _local(a, jid):
    src = a["uri"]
    if not os.path.isfile(src):
        raise Err("unavailable", "تعذّر فتح الملف. اختره من جديد.")
    mode = a.get("mode", "cut")
    audio = mode == "mp3"
    start = a.get("start") or -1
    start = start if start > 0 else 0.0
    total = probe(src)["duration"]
    length = total
    if not audio and (a.get("end") or -1) > 0:
        end = min(a["end"], total) if total else a["end"]
        if total and start >= total:
            raise Err("format", "وقت البداية بعد نهاية الفيديو.")
        length = end - start
    sext = ext_of(src) or "mp4"
    ext = "mp3" if audio else ("mp4" if sext in ("mp4", "m4v", "mov", "3gp") else "mkv")
    folder = out_dir(audio)
    base = safe_name(a.get("title") or "") or safe_name(os.path.splitext(os.path.basename(src))[0]) or "ملف"
    out = unique_path(folder, base, ext)
    if audio:
        run_ffmpeg(jid, ["-y", "-i", src, "-map", "0:a:0", "-vn", "-c:a", "libmp3lame", "-q:a", "2", "-map_metadata", "0", out], length)
    else:
        head = ["-y", "-ss", "%.3f" % start, "-i", src, "-t", "%.3f" % length, "-map", "0:v:0?", "-map", "0:a:0?"]
        copy = head + ["-c", "copy", "-avoid_negative_ts", "make_zero", "-movflags", "+faststart", out]
        prec = head + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out]
        if a.get("precise"):
            try:
                run_ffmpeg(jid, prec, length)
            except Err as e:
                if e.code == "cancelled":
                    raise
                run_ffmpeg(jid, copy, length)
        else:
            run_ffmpeg(jid, copy, length)
    if not os.path.exists(out) or os.path.getsize(out) == 0:
        raise Err("convert", "لم يُنتج الملف. ربما صيغته غير مدعومة.")
    result_event(jid, out, audio)


def _mix(a, jid):
    cfg = a["config"]
    clips = cfg.get("clips") or []
    if not clips:
        raise Err("format", "أضف فيديو أو صورة واحدة على الأقل.")
    keep = bool(cfg.get("keepOriginal", True))
    vol = max(0.0, min(100.0, float(cfg.get("volume", 100)))) / 100.0
    img_dur = max(1.0, min(30.0, float(cfg.get("imgDur", 3))))
    asp = cfg.get("aspect", "v")
    w, h = (1280, 720) if asp == "h" else (720, 1280) if asp == "v" else (720, 720)
    music = cfg.get("music")
    args = ["-y"]
    filt, labels, total = [], "", 0.0
    n = len(clips)
    for i, c in enumerate(clips):
        path = c["uri"]
        if not os.path.isfile(path):
            raise Err("unavailable", "تعذّر فتح أحد الملفات. اخترها من جديد.")
        is_img = c.get("type") == "image"
        pr = {"audio": False}
        if is_img:
            ln = img_dur
            args += ["-loop", "1", "-framerate", "30", "-t", "%.3f" % ln, "-i", path]
        else:
            pr = probe(path)
            full = pr["duration"]
            st = c.get("start") or -1
            st = st if st > 0 else 0.0
            en = c.get("end") or -1
            en = en if en > 0 and (full <= 0 or en < full) else full
            ln = en - st if en > st else full
            if ln <= 0:
                raise Err("format", "تعذّر قراءة مدة أحد الفيديوهات.")
            if st > 0:
                args += ["-ss", "%.3f" % st]
            args += ["-t", "%.3f" % ln, "-i", path]
        total += ln
        filt.append("[%d:v]scale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=30,format=yuv420p[v%d]" % (i, w, h, w, h, i))
        labels += "[v%d]" % i
        if keep:
            if not is_img and pr["audio"]:
                filt.append("[%d:a]aresample=44100,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS[a%d]" % (i, i))
            else:
                filt.append("anullsrc=r=44100:cl=stereo,atrim=0:%.3f,asetpts=PTS-STARTPTS[a%d]" % (ln, i))
            labels += "[a%d]" % i
    midx = -1
    if music and music.get("uri"):
        if not os.path.isfile(music["uri"]):
            raise Err("unavailable", "تعذّر فتح ملف الموسيقى. اخترها من جديد.")
        args += ["-stream_loop", "-1", "-i", music["uri"]]
        midx = n
    filt.append("%sconcat=n=%d:v=1:a=%d[v]%s" % (labels, n, 1 if keep else 0, "[a]" if keep else ""))
    amap = None
    if midx >= 0:
        if keep:
            filt.append("[%d:a]volume=%.2f,aresample=44100,aformat=channel_layouts=stereo[m]" % (midx, vol))
            filt.append("[a][m]amix=inputs=2:duration=first:dropout_transition=0,volume=1.8[ao]")
        else:
            filt.append("[%d:a]volume=%.2f,aresample=44100,aformat=channel_layouts=stereo[ao]" % (midx, vol))
        amap = "[ao]"
    elif keep:
        amap = "[a]"
    folder = out_dir(False)
    out = unique_path(folder, safe_name(a.get("title") or "") or "تركيب", "mp4")
    base = args + ["-filter_complex", ";".join(filt), "-map", "[v]"] + (["-map", amap] if amap else [])
    tail = (["-c:a", "aac", "-b:a", "160k"] if amap else []) + ["-t", "%.3f" % total, "-movflags", "+faststart", out]
    x264 = base + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-r", "30"] + tail
    mp4v = base + ["-c:v", "mpeg4", "-q:v", "4", "-pix_fmt", "yuv420p", "-r", "30"] + tail
    try:
        run_ffmpeg(jid, x264, total)
    except Err as e:
        if e.code == "cancelled":
            raise
        run_ffmpeg(jid, mp4v, total)
    if not os.path.exists(out) or os.path.getsize(out) == 0:
        raise Err("convert", "لم يُنتج الفيديو. ربما إحدى الصيغ غير مدعومة.")
    result_event(jid, out, False)


def m_makeStoryReady(a):
    src = a["uri"]
    pr = probe(src)
    if 0 < pr["duration"] <= 59.9:
        return {"unchanged": True}
    base = safe_name(os.path.splitext(a.get("name") or os.path.basename(src))[0]) + " (ستوري)"
    out = unique_path(os.path.dirname(src), base, "mp4")
    jid = "story-" + secrets.token_hex(4)
    CANCEL[jid] = threading.Event()
    try:
        run_ffmpeg(jid, ["-y", "-i", src, "-t", "59", "-map", "0:v:0?", "-map", "0:a:0?", "-c", "copy", "-movflags", "+faststart", out], 59)
    except Err:
        raise Err("story_failed", "تعذّر تجهيز الفيديو للستوري.")
    finally:
        CANCEL.pop(jid, None)
    ALLOWED.add(os.path.abspath(out))
    return {"unchanged": False, "uri": out, "name": os.path.basename(out), "size": os.path.getsize(out),
            "mime": "video/mp4", "folder": os.path.dirname(out)}


def m_openFile(a):
    p = a.get("uri", "")
    if not os.path.exists(p):
        raise Err("open_failed", "تعذّر فتح الملف. ربما تم حذفه.")
    try:
        if os.name == "nt":
            os.startfile(p)  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", p])
        else:
            subprocess.Popen(["xdg-open", p])
    except Exception:
        raise Err("no_app", "لا يوجد تطبيق لفتح هذا الملف.")
    return {}


def m_shareFile(a):
    p = a.get("uri", "")
    try:
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(p)])
    except Exception:
        raise Err("share_failed", "تعذّر فتح المجلد.")
    return {}


def m_deleteFile(a):
    try:
        os.remove(a.get("uri", ""))
        return {"deleted": True}
    except OSError:
        return {"deleted": False}


METHODS = {
    "appInfo": m_appInfo, "getActive": m_getActive, "ensurePermissions": m_ensurePermissions, "clearWebCache": m_clearWebCache,
    "loginStatus": m_loginStatus, "logout": m_logout, "checkAppUpdate": m_checkAppUpdate, "updateEngine": m_updateEngine,
    "analyze": m_analyze, "download": m_download, "cancel": m_cancel, "pickVideos": m_pickVideos,
    "localProcess": thread_job(_local), "localMix": thread_job(_mix), "makeStoryReady": m_makeStoryReady,
    "openFile": m_openFile, "shareFile": m_shareFile, "deleteFile": m_deleteFile,
    "sniff": unsupported("التقاط الفيديو من الصفحات متاح في تطبيق الهاتف. جرّب لصق رابط الفيديو مباشرة."),
    "openLogin": unsupported("تسجيل الدخول متاح في تطبيق الهاتف فقط."),
    "downloadAndInstallApk": m_downloadAndInstallApk,
}


# ------------------------------------------------------------------ السيرفر المحلي
TOKEN = secrets.token_urlsafe(24)
ROOT = None


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _host_ok(self):
        h = (self.headers.get("Host") or "").split(":")[0]
        return h in ("127.0.0.1", "localhost")

    def _send(self, code, body=b"", ctype="application/json; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, b"forbidden", "text/plain")
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        path = urllib.parse.unquote(u.path)
        if path == "/api/ping":
            LAST_PING[0] = time.time()
            return self._json({"ok": True, "app": "manzel"})
        if path == "/api/events":
            if q.get("k", [""])[0] != TOKEN:
                return self._send(403, b"{}")
            since = int(q.get("since", ["0"])[0])
            end = time.time() + 20
            with COND:
                while SEQ <= since and time.time() < end:
                    COND.wait(timeout=max(0.1, end - time.time()))
                out = [{"n": n, "ev": ev, "data": d} for (n, ev, d) in EVENTS if n > since]
                seq = SEQ
            return self._json({"seq": seq, "events": out})
        if path == "/file":
            return self._file(q)
        if path in ("/", "/index.html"):
            html = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
            inj = '<script>window.MANZEL_DESKTOP=1;window.MANZEL_TOKEN=%s;</script>' % json.dumps(TOKEN)
            html = html.replace("<head>", "<head>" + inj, 1)
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        fp = os.path.abspath(os.path.join(ROOT, path.lstrip("/")))
        if not fp.startswith(ROOT + os.sep) or not os.path.isfile(fp):
            return self._send(404, b"not found", "text/plain")
        ct = mimetypes.guess_type(fp)[0] or "application/octet-stream"
        if fp.endswith(".js"):
            ct = "text/javascript; charset=utf-8"
        elif fp.endswith(".css"):
            ct = "text/css; charset=utf-8"
        with open(fp, "rb") as f:
            self._send(200, f.read(), ct)

    do_HEAD = do_GET

    def _file(self, q):
        if q.get("k", [""])[0] != TOKEN:
            return self._send(403, b"forbidden", "text/plain")
        p = os.path.abspath(q.get("p", [""])[0])
        if p not in ALLOWED or not os.path.isfile(p):
            return self._send(404, b"not found", "text/plain")
        size = os.path.getsize(p)
        ct = mimetypes.guess_type(p)[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        start, end, code = 0, size - 1, 200
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                elif m.group(2):
                    start = max(0, size - int(m.group(2)))
                end = min(end, size - 1)
                code = 206
        length = max(0, end - start + 1)
        self.send_response(code)
        self.send_header("Content-Type", ct)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if code == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            with open(p, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(262144, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionError, OSError):
            pass

    def do_POST(self):
        if not self._host_ok() or self.headers.get("X-Token") != TOKEN:
            return self._send(403, b"{}")
        m = re.match(r"^/api/([A-Za-z]+)$", self.path)
        if not m or m.group(1) not in METHODS:
            return self._json({"ok": False, "code": "unknown", "message": "غير مدعوم"}, 404)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            args = json.loads(self.rfile.read(n) or b"{}")
            res = METHODS[m.group(1)](args)
            self._json({"ok": True, "data": res})
        except Err as e:
            self._json({"ok": False, "code": e.code, "message": e.message, "detail": e.detail})
        except Exception as e:  # noqa
            c = classify(str(e))
            self._json({"ok": False, "code": c.code, "message": c.message, "detail": str(e)[-300:]})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def already_running(port):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/ping" % port, timeout=2) as r:
            return json.loads(r.read()).get("app") == "manzel"
    except Exception:
        return False


def find_browser():
    pf = [os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")]
    rel = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe", r"BraveSoftware\Brave-Browser\Application\brave.exe"]
    for r in rel:
        for b in pf:
            if b and os.path.isfile(os.path.join(b, r)):
                return os.path.join(b, r)
    for n in ("msedge", "google-chrome", "chromium", "chrome"):
        p = shutil.which(n)
        if p:
            return p
    return None


def open_window(url):
    b = find_browser()
    if b:
        prof = os.path.join(data_dir(), "profile")
        try:
            return subprocess.Popen([b, "--app=" + url, "--user-data-dir=" + prof, "--window-size=540,920",
                                     "--no-first-run", "--no-default-browser-check"])
        except Exception:
            pass
    import webbrowser
    webbrowser.open(url)
    return None


def main():
    global ROOT
    ROOT = web_root()
    for suffix in (".old", ".new"):  # تنظيف بقايا التحديث السابق
        try:
            os.remove(sys.executable + suffix)
        except OSError:
            pass
    try:
        srv = Server(("127.0.0.1", PORT), H)
    except OSError:
        if already_running(PORT):
            open_window("http://127.0.0.1:%d/" % PORT)
            return
        srv = Server(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    t0 = time.time()
    proc = open_window("http://127.0.0.1:%d/" % port)
    BROWSER[0] = proc
    handoff = False
    while True:
        time.sleep(1.5)
        now = time.time()
        if proc is not None and proc.poll() is not None:
            if now - t0 > 10 and not handoff:
                break  # أُغلقت النافذة
            handoff = True
        stale = now - LAST_PING[0]
        if (handoff or proc is None) and stale > 90 and now - t0 > 30:
            break
    os._exit(0)


if __name__ == "__main__":
    main()
