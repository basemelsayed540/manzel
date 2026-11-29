# -*- coding: utf-8 -*-
"""منزّل للكمبيوتر — برنامج ويندوز واحد (exe) لتحميل الفيديو من الروابط العامة.
كل شيء مدمج: محرك yt-dlp و ffmpeg. لا يحتاج تثبيت أي شيء آخر.
للاستخدام الشخصي على محتوى عام أو تملكه. لا يتجاوز أي حماية أو DRM."""
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import yt_dlp

APP_NAME = "منزّل"
VERSION = "1.0.0"

QUALITIES = [
    ("أعلى جودة (MP4)", "bv*+ba/b", False),
    ("1080p", "bv*[height<=1080]+ba/b[height<=1080]/b", False),
    ("720p", "bv*[height<=720]+ba/b[height<=720]/b", False),
    ("480p", "bv*[height<=480]+ba/b[height<=480]/b", False),
    ("صوت فقط MP3", "bestaudio/best", True),
]

ERRORS = [
    ("private", "الفيديو خاص أو يحتاج تسجيل دخول. البرنامج يحمّل الروابط العامة فقط."),
    ("login", "الفيديو خاص أو يحتاج تسجيل دخول. البرنامج يحمّل الروابط العامة فقط."),
    ("drm", "هذا المحتوى محمي بـ DRM ولا يمكن تحميله."),
    ("unsupported url", "الرابط غير مدعوم أو ليس رابط فيديو عاماً."),
    ("is not a valid url", "هذا ليس رابطاً صحيحاً."),
    ("unable to download", "مشكلة في الاتصال بالإنترنت أو الموقع. أعد المحاولة."),
    ("urlopen error", "لا يوجد اتصال بالإنترنت."),
    ("http error 403", "الموقع رفض الطلب (403)."),
    ("http error 429", "طلبات كثيرة. انتظر قليلاً ثم أعد المحاولة."),
    ("video unavailable", "الفيديو غير متاح أو تم حذفه."),
]


def friendly_error(msg):
    low = (msg or "").lower()
    for key, text in ERRORS:
        if key in low:
            return text
    return "تعذّر إتمام العملية. تأكد من الرابط والاتصال، أو أن الموقع غيّر طريقة العرض."


def resource_dir():
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def ffmpeg_location():
    exe = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    p = os.path.join(resource_dir(), exe)
    return resource_dir() if os.path.exists(p) else None


def default_folder():
    base = os.path.join(os.path.expanduser("~"), "Videos")
    if not os.path.isdir(base):
        base = os.path.expanduser("~")
    return os.path.join(base, "Manzel")


def extract_url(text):
    m = re.search(r"https?://[^\s<>\"']+", text or "")
    return re.sub(r"[)\].,;،؛!؟]+$", "", m.group(0)) if m else ""


def safe_name(n):
    n = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", n or "").strip(" .")
    return n[:120]


class Cancelled(Exception):
    pass


def download(url, folder, qidx, custom_name, on_progress, cancel_flag):
    """يحمّل رابطاً واحداً. on_progress(percent, text). يرجع اسم الملف النهائي."""
    _, fmt, audio = QUALITIES[qidx]
    os.makedirs(folder, exist_ok=True)
    name = safe_name(custom_name)
    tmpl = (name if name else "%(title).120B") + ".%(ext)s"
    state = {"file": ""}

    def hook(d):
        if cancel_flag.is_set():
            raise Cancelled()
        if d.get("status") == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            pct = (d.get("downloaded_bytes", 0) / tot * 100) if tot else 0
            sp = d.get("speed")
            txt = "%.0f%%" % pct
            if sp:
                txt += "  •  %.1f MB/s" % (sp / 1048576)
            on_progress(min(pct, 99), txt)
        elif d.get("status") == "finished":
            state["file"] = d.get("filename", "")
            on_progress(99, "جاري المعالجة…")

    opts = {
        "format": fmt,
        "outtmpl": os.path.join(folder, tmpl),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [hook],
        "restrictfilenames": False,
        "windowsfilenames": True,
        "retries": 5,
        "fragment_retries": 5,
        "noprogress": True,
    }
    loc = ffmpeg_location()
    if loc:
        opts["ffmpeg_location"] = loc
    if audio:
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]
    else:
        opts["merge_output_format"] = "mp4"
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        path = ""
        try:
            path = ydl.prepare_filename(info)
            if audio:
                path = os.path.splitext(path)[0] + ".mp3"
            else:
                mp4 = os.path.splitext(path)[0] + ".mp4"
                path = mp4 if os.path.exists(mp4) else path
        except Exception:
            path = state["file"]
    return path


def open_folder(path):
    try:
        if os.name == "nt":
            os.startfile(path)  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        pass


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("%s — تحميل الفيديو" % APP_NAME)
        self.geometry("760x560")
        self.minsize(680, 500)
        self.items = []  # dict: url, status, pct, iid
        self.q = queue.Queue()
        self.cancel = threading.Event()
        self.busy = False
        self.folder = tk.StringVar(value=default_folder())
        self.quality = tk.StringVar(value=QUALITIES[0][0])
        self.name = tk.StringVar()
        self.url = tk.StringVar()
        self.status = tk.StringVar(value="ألصق رابط فيديو عام وأضفه للقائمة.")
        self._style()
        self._build()
        self.after(100, self._pump)

    def _style(self):
        st = ttk.Style(self)
        try:
            st.theme_use("vista" if os.name == "nt" else "clam")
        except Exception:
            pass
        self.font = ("Segoe UI", 11)
        self.option_add("*Font", self.font)
        st.configure("Treeview", rowheight=28)
        st.configure("Accent.TButton", font=("Segoe UI", 11, "bold"))

    def _build(self):
        pad = {"padx": 12, "pady": 6}
        top = ttk.Frame(self)
        top.pack(fill="x", **pad)
        ttk.Button(top, text="إضافة", command=self.add_url).pack(side="left")
        ttk.Button(top, text="لصق", command=self.paste).pack(side="left", padx=(6, 0))
        e = ttk.Entry(top, textvariable=self.url, justify="right")
        e.pack(side="right", fill="x", expand=True, padx=(0, 0))
        e.bind("<Return>", lambda _e: self.add_url())
        ttk.Label(top, text=" الرابط:").pack(side="right")
        self.entry = e

        opt = ttk.Frame(self)
        opt.pack(fill="x", **pad)
        ttk.Combobox(opt, textvariable=self.quality, state="readonly", width=20,
                     values=[q[0] for q in QUALITIES], justify="right").pack(side="right")
        ttk.Label(opt, text="الجودة:").pack(side="right", padx=(12, 4))
        ttk.Entry(opt, textvariable=self.name, width=26, justify="right").pack(side="right")
        ttk.Label(opt, text="اسم الملف (اختياري، لرابط واحد):").pack(side="right", padx=(12, 4))

        fol = ttk.Frame(self)
        fol.pack(fill="x", **pad)
        ttk.Button(fol, text="اختيار…", command=self.choose_folder).pack(side="left")
        ttk.Button(fol, text="فتح المجلد", command=lambda: open_folder(self._ensure_folder())).pack(side="left", padx=(6, 0))
        ttk.Entry(fol, textvariable=self.folder, justify="left").pack(side="right", fill="x", expand=True)
        ttk.Label(fol, text="مكان الحفظ: ").pack(side="right")

        mid = ttk.Frame(self)
        mid.pack(fill="both", expand=True, **pad)
        cols = ("status", "pct", "url")
        self.tree = ttk.Treeview(mid, columns=cols, show="headings", selectmode="extended")
        self.tree.heading("url", text="الرابط", anchor="e")
        self.tree.heading("pct", text="التقدم", anchor="center")
        self.tree.heading("status", text="الحالة", anchor="center")
        self.tree.column("url", width=420, anchor="e")
        self.tree.column("pct", width=130, anchor="center")
        self.tree.column("status", width=140, anchor="center")
        sb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="left", fill="y")
        self.tree.pack(side="right", fill="both", expand=True)

        self.bar = ttk.Progressbar(self, maximum=100)
        self.bar.pack(fill="x", padx=12, pady=(0, 4))
        ttk.Label(self, textvariable=self.status, anchor="e", justify="right").pack(fill="x", padx=12)

        btns = ttk.Frame(self)
        btns.pack(fill="x", padx=12, pady=10)
        self.go = ttk.Button(btns, text="تحميل الكل", style="Accent.TButton", command=self.start)
        self.go.pack(side="right")
        self.stop = ttk.Button(btns, text="إيقاف", command=self.stop_all, state="disabled")
        self.stop.pack(side="right", padx=6)
        ttk.Button(btns, text="حذف المحدد", command=self.remove_sel).pack(side="left")
        ttk.Button(btns, text="مسح الكل", command=self.clear_all).pack(side="left", padx=6)

        ttk.Label(self, text="للاستخدام الشخصي على محتوى عام أو تملكه. لا يتجاوز أي حماية أو DRM.",
                  foreground="#666").pack(pady=(0, 8))

    # ---- القائمة
    def paste(self):
        try:
            t = self.clipboard_get()
        except tk.TclError:
            t = ""
        u = extract_url(t)
        if not u:
            self.status.set("الحافظة لا تحتوي على رابط. انسخ رابط الفيديو أولاً.")
            return
        self.url.set(u)
        self.add_url()

    def add_url(self):
        u = extract_url(self.url.get()) or self.url.get().strip()
        if not re.match(r"^https?://", u, re.I):
            self.status.set("هذا ليس رابطاً صحيحاً. انسخ الرابط كاملاً (يبدأ بـ https://).")
            return
        if any(i["url"] == u and i["status"] != "تم" for i in self.items):
            self.status.set("هذا الرابط موجود بالفعل في القائمة.")
            return
        iid = self.tree.insert("", "end", values=("في الانتظار", "", u))
        self.items.append({"url": u, "status": "في الانتظار", "iid": iid})
        self.url.set("")
        self.status.set("تمت الإضافة. أضف المزيد أو اضغط «تحميل الكل».")

    def _set(self, it, status=None, pct=None):
        if status is not None:
            it["status"] = status
        cur = self.tree.item(it["iid"], "values")
        self.tree.item(it["iid"], values=(it["status"] if status is None else status, cur[1] if pct is None else pct, cur[2]))

    def remove_sel(self):
        if self.busy:
            return
        for iid in self.tree.selection():
            self.tree.delete(iid)
            self.items = [i for i in self.items if i["iid"] != iid]

    def clear_all(self):
        if self.busy:
            return
        for i in self.items:
            self.tree.delete(i["iid"])
        self.items = []
        self.bar["value"] = 0
        self.status.set("تم مسح القائمة.")

    def choose_folder(self):
        d = filedialog.askdirectory(initialdir=self.folder.get() or None)
        if d:
            self.folder.set(d)

    def _ensure_folder(self):
        p = self.folder.get().strip() or default_folder()
        try:
            os.makedirs(p, exist_ok=True)
        except Exception:
            p = default_folder()
            os.makedirs(p, exist_ok=True)
        return p

    # ---- التنفيذ
    def start(self):
        if self.busy:
            return
        todo = [i for i in self.items if i["status"] != "تم"]
        if not todo:
            self.status.set("لا توجد روابط للتحميل. أضف رابطاً أولاً.")
            return
        if self.url.get().strip():
            self.add_url()
            todo = [i for i in self.items if i["status"] != "تم"]
        try:
            folder = self._ensure_folder()
        except Exception:
            messagebox.showerror(APP_NAME, "تعذّر إنشاء مجلد الحفظ. اختر مجلداً آخر.")
            return
        qidx = [q[0] for q in QUALITIES].index(self.quality.get())
        name = self.name.get() if len(todo) == 1 else ""
        self.cancel.clear()
        self.busy = True
        self.go.configure(state="disabled")
        self.stop.configure(state="normal")
        threading.Thread(target=self._worker, args=(todo, folder, qidx, name), daemon=True).start()

    def stop_all(self):
        self.cancel.set()
        self.status.set("جاري الإيقاف…")

    def _worker(self, todo, folder, qidx, name):
        ok = bad = 0
        last = folder
        for n, it in enumerate(todo, 1):
            if self.cancel.is_set():
                break
            self.q.put(("item", it, "جاري التحميل", "0%"))
            self.q.put(("msg", "جاري تحميل %d من %d…" % (n, len(todo))))
            try:
                path = download(it["url"], folder, qidx, name,
                                lambda p, t, it=it: self.q.put(("prog", it, p, t)), self.cancel)
                ok += 1
                if path:
                    last = os.path.dirname(path) or folder
                self.q.put(("item", it, "تم", "100%"))
            except Cancelled:
                self.q.put(("item", it, "أُوقف", ""))
                break
            except Exception as e:  # noqa
                if self.cancel.is_set():
                    self.q.put(("item", it, "أُوقف", ""))
                    break
                bad += 1
                self.q.put(("item", it, "فشل", ""))
                self.q.put(("msg", friendly_error(str(e))))
        self.q.put(("end", ok, bad, last))

    def _pump(self):
        try:
            while True:
                m = self.q.get_nowait()
                k = m[0]
                if k == "item":
                    self._set(m[1], m[2], m[3])
                elif k == "prog":
                    self.bar["value"] = m[2]
                    self._set(m[1], None, m[3])
                elif k == "msg":
                    self.status.set(m[1])
                elif k == "end":
                    self.busy = False
                    self.go.configure(state="normal")
                    self.stop.configure(state="disabled")
                    self.bar["value"] = 0
                    ok, bad = m[1], m[2]
                    if ok and not bad:
                        self.status.set("اكتمل: تم حفظ %d في %s" % (ok, m[3]))
                    elif ok or bad:
                        self.status.set("نجح %d وفشل %d. راجع الحالة في القائمة." % (ok, bad))
                    else:
                        self.status.set("لم يتم تحميل شيء.")
                    if ok:
                        if messagebox.askyesno(APP_NAME, "تم التحميل. فتح المجلد؟"):
                            open_folder(m[3])
        except queue.Empty:
            pass
        self.after(100, self._pump)


def main():
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    App().mainloop()


if __name__ == "__main__":
    main()
