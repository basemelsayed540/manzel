/* جسر الواجهة ↔ Native (Capacitor plugin "Manzel").
 * لو التطبيق يعمل في متصفح عادي (بدون Capacitor) يتحول تلقائياً لوضع "تجريبي" يحاكي النتائج،
 * وده بس لاختبار الواجهة — لا يحمّل شيئاً فعلياً. */
(function () {
  'use strict';
  var cap = window.Capacitor;
  var isNative = !!(cap && typeof cap.isNativePlatform === 'function' && cap.isNativePlatform());
  var listeners = {};

  function fire(ev, data) {
    (listeners[ev] || []).slice().forEach(function (cb) { try { cb(data); } catch (e) { console.error(e); } });
  }
  function on(ev, cb) { (listeners[ev] = listeners[ev] || []).push(cb); }

  /* ---------------------- نسخة الكمبيوتر (Windows): نفس الواجهة، والمعالجة في برنامج على جهازك ---------------------- */
  if (window.MANZEL_DESKTOP) {
    var TOKEN = window.MANZEL_TOKEN || '';
    var seq = 0;
    function poll() {
      fetch('/api/events?since=' + seq + '&k=' + encodeURIComponent(TOKEN)).then(function (r) { return r.json(); }).then(function (j) {
        seq = j.seq;
        (j.events || []).forEach(function (e) { fire(e.ev, e.data); });
        poll();
      }, function () { setTimeout(poll, 1500); });
    }
    function beat() { fetch('/api/ping').catch(function () {}); }
    poll(); beat(); setInterval(beat, 4000);

    function trimmer(a) {
      return new Promise(function (resolve, reject) {
        if (!document.getElementById('trimCss')) {
          var st = document.createElement('style'); st.id = 'trimCss';
          st.textContent =
            '.trim-ov{position:fixed;inset:0;z-index:9999;background:#000;display:flex;flex-direction:column;color:#fff;font-family:inherit}' +
            '.trim-top{display:flex;align-items:center;padding:10px 12px;gap:8px}.trim-top b{flex:1;text-align:center;font-size:17px}' +
            '.trim-top button{background:#222;color:#fff;border:0;border-radius:10px;padding:10px 16px;font:inherit;cursor:pointer}' +
            '.trim-ov video{flex:1;min-height:0;width:100%;background:#000;object-fit:contain;cursor:pointer}' +
            '.trim-info{text-align:center;font-size:14px;padding:10px 12px 6px;direction:rtl}' +
            '.trim-bar{position:relative;height:64px;margin:4px 28px;direction:ltr;touch-action:none;user-select:none;background:#222;border-radius:4px}' +
            '.trim-bar canvas{position:absolute;inset:0;width:100%;height:100%;border-radius:4px}' +
            '.trim-dim{position:absolute;top:0;bottom:0;background:rgba(0,0,0,.7)}' +
            '.trim-sel{position:absolute;top:0;bottom:0;border-top:3px solid #fff;border-bottom:3px solid #fff;box-sizing:border-box;pointer-events:none}' +
            '.trim-h{position:absolute;top:0;bottom:0;width:18px;background:#fff;border-radius:7px;cursor:ew-resize;display:grid;place-items:center}' +
            '.trim-h i{width:3px;height:26px;background:#666;border-radius:2px;display:block}' +
            '.trim-head{position:absolute;top:0;bottom:0;width:2px;background:#fff;pointer-events:none}' +
            '.trim-foot{display:flex;flex-direction:column;align-items:center;gap:8px;padding:8px 14px 14px}' +
            '.trim-foot label{font-size:14px;display:flex;gap:8px;align-items:center;cursor:pointer}' +
            '.trim-done{width:100%;max-width:520px;min-height:52px;border:0;border-radius:14px;background:var(--accent,#C2410C);color:#fff;font:inherit;font-size:16px;font-weight:700;cursor:pointer}';
          document.head.appendChild(st);
        }
        var src = !a.uri ? '' : (/^https?:\/\//i.test(a.uri) ? a.uri : '/file?p=' + encodeURIComponent(a.uri) + '&k=' + encodeURIComponent(TOKEN));
        var ov = document.createElement('div'); ov.className = 'trim-ov'; ov.setAttribute('dir', 'rtl');
        ov.innerHTML = '<div class="trim-top"><button type="button" class="tc">إلغاء</button><b>قص الفيديو</b><span style="width:64px"></span></div>' +
          '<video playsinline preload="auto"></video><div class="trim-info"></div>' +
          '<div class="trim-bar"><canvas></canvas><div class="trim-dim dl"></div><div class="trim-dim dr"></div><div class="trim-sel"></div>' +
          '<div class="trim-head"></div><div class="trim-h hs"><i></i></div><div class="trim-h he"><i></i></div></div>' +
          '<div class="trim-foot"><label><input type="checkbox" class="story"> ستوري: حد أقصى 60 ثانية</label>' +
          '<button type="button" class="trim-done">تم — استخدم هذا المقطع</button></div>';
        document.body.appendChild(ov);
        var $ = function (s) { return ov.querySelector(s); };
        var v = $('video'), bar = $('.trim-bar'), cv = $('canvas');
        var D = 0, S = 0, E = 0, maxLen = 0, drag = null, ready = false;
        function fmt(t) { t = Math.max(0, t); var s = Math.floor(t); return Math.floor(s / 60) + ':' + ('0' + (s % 60)).slice(-2) + '.' + Math.floor((t - s) * 10); }
        function minLen() { return Math.max(0.2, Math.min(1, D / 2)); }
        function pos(t) { return D ? (t / D) * bar.clientWidth : 0; }
        function layout() {
          var W = bar.clientWidth, sx = pos(S), ex = pos(E);
          $('.dl').style.cssText = 'left:0;width:' + sx + 'px'; $('.dr').style.cssText = 'left:' + ex + 'px;width:' + (W - ex) + 'px';
          $('.trim-sel').style.cssText = 'left:' + sx + 'px;width:' + (ex - sx) + 'px';
          $('.hs').style.left = (sx - 18) + 'px'; $('.he').style.left = ex + 'px';
          $('.trim-info').textContent = 'البداية ' + fmt(S) + '   •   المدة ' + fmt(E - S) + '   •   النهاية ' + fmt(E);
        }
        function close() { clearInterval(tick); try { v.pause(); v.removeAttribute('src'); v.load(); } catch (e) {} ov.remove(); }
        function fail(msg) { close(); var e = new Error(msg); e.code = 'unknown'; reject(e); }
        var noPrev = false;
        function init(dur, withVideo) {
          D = dur; if (!D || !isFinite(D)) return fail('تعذّر قراءة مدة الفيديو.');
          var s = a.start > 0 ? a.start : 0, e = a.end > s ? Math.min(a.end, D) : (D > 60 ? 60 : D);
          S = s; E = e; ready = true; layout();
          if (withVideo) { v.currentTime = S; v.play().catch(function () {}); thumbs(); }
          else { noPrev = true; v.style.display = 'none'; var n = document.createElement('div'); n.style.cssText = 'flex:1;display:grid;place-items:center;color:#aaa;padding:20px;text-align:center'; n.textContent = 'المعاينة غير متاحة لهذا الرابط. حدّد المقطع بالمقبضين وسيُحمَّل هذا الجزء فقط.'; v.parentNode.insertBefore(n, v); }
        }
        v.addEventListener('error', function () { if (!ready && a.duration > 0) init(a.duration, false); else if (!ready) fail('تعذّرت معاينة هذا الفيديو.'); });
        v.addEventListener('loadedmetadata', function () {
          var d = (v.duration && isFinite(v.duration)) ? v.duration : (a.duration || 0);
          init(d, true);
        });
        if (src) v.src = src; else if (a.duration > 0) init(a.duration, false); else fail('تعذّر قراءة مدة الفيديو.');
        var tick = setInterval(function () {
          if (!ready || drag || noPrev) return;
          if (v.currentTime >= E || v.currentTime < S - 0.3) v.currentTime = S;
          var hd = $('.trim-head'); if (v.currentTime >= S && v.currentTime <= E) { hd.style.display = ''; hd.style.left = pos(v.currentTime) + 'px'; } else hd.style.display = 'none';
        }, 50);
        v.addEventListener('click', function () { if (v.paused) v.play().catch(function () {}); else v.pause(); });
        function thumbs() {
          var tv = document.createElement('video'); tv.muted = true; tv.preload = 'auto'; tv.src = src;
          var n = 10, i = 0, W = bar.clientWidth || 300, H = 64, dpr = window.devicePixelRatio || 1;
          cv.width = W * dpr; cv.height = H * dpr; var g = cv.getContext('2d');
          function next() {
            if (i >= n || !document.body.contains(ov)) return;
            tv.currentTime = D * (2 * i + 1) / (2 * n);
          }
          tv.addEventListener('seeked', function () {
            try {
              var sw = W / n * dpr, sh = H * dpr, ar = tv.videoWidth / tv.videoHeight, dw = sh * ar, sx = 0, sy = 0, sW = tv.videoWidth, sH = tv.videoHeight;
              if (dw > sw) { sW = tv.videoHeight * (sw / sh); sx = (tv.videoWidth - sW) / 2; }
              g.drawImage(tv, sx, sy, sW, sH, i * sw, 0, sw, sh);
            } catch (e) {}
            i++; next();
          });
          tv.addEventListener('loadeddata', next);
        }
        function clamp(x) { var r = bar.getBoundingClientRect(); return Math.max(0, Math.min(1, (x - r.left) / r.width)) * D; }
        function onDown(which) { return function (ev) { ev.preventDefault(); drag = which; v.pause(); try { ev.target.setPointerCapture(ev.pointerId); } catch (e) {} }; }
        $('.hs').addEventListener('pointerdown', onDown('s')); $('.he').addEventListener('pointerdown', onDown('e'));
        window.addEventListener('pointermove', move); window.addEventListener('pointerup', up);
        function move(ev) {
          if (!drag) return;
          var t = clamp(ev.clientX);
          if (drag === 's') { t = Math.min(t, E - minLen()); if (maxLen && E - t > maxLen) t = E - maxLen; S = Math.max(0, t); if (!noPrev) v.currentTime = S; }
          else { t = Math.max(t, S + minLen()); if (maxLen && t - S > maxLen) t = S + maxLen; E = Math.min(D, t); if (!noPrev) v.currentTime = E; }
          layout();
        }
        function up() { if (!drag) return; drag = null; if (noPrev) return; v.currentTime = S; v.play().catch(function () {}); }
        $('.story').addEventListener('change', function () {
          maxLen = this.checked ? 60 : 0;
          if (maxLen && E - S > maxLen) { E = Math.min(S + maxLen, D); layout(); }
        });
        function cleanup() { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); }
        $('.tc').addEventListener('click', function () { cleanup(); close(); var e = new Error('تم إلغاء القص.'); e.code = 'cancelled'; reject(e); });
        $('.trim-done').addEventListener('click', function () { cleanup(); var r = { start: S, end: E }; close(); resolve(r); });
        window.addEventListener('resize', layout);
      });
    }

    window.Native = {
      isNative: true,
      desktop: true,
      on: on,
      call: function (method, args) {
        args = args || {};
        if (method === 'openTrimmer') return trimmer(args);
        if (method === 'readClipboard') {
          return (navigator.clipboard && navigator.clipboard.readText)
            ? navigator.clipboard.readText().then(function (t) { return { text: t }; }, function () { return { text: '' }; })
            : Promise.resolve({ text: '' });
        }
        return fetch('/api/' + method, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Token': TOKEN }, body: JSON.stringify(args) })
          .then(function (r) { return r.json(); })
          .then(function (j) {
            if (j.ok) return j.data;
            var e = new Error(j.message || 'خطأ غير معروف'); e.code = j.code || 'unknown'; e.detail = j.detail; throw e;
          }, function () { var e = new Error('تعذّر الاتصال بالبرنامج. أعد تشغيله.'); e.code = 'unknown'; throw e; });
      }
    };
    return;
  }

  if (isNative) {
    var P = (cap.Plugins && cap.Plugins.Manzel) || cap.registerPlugin('Manzel');
    ['started', 'progress', 'done', 'failed', 'apkProgress'].forEach(function (ev) {
      P.addListener(ev, function (d) { fire(ev, d); });
    });
    window.Native = {
      isNative: true,
      on: on,
      call: function (method, args) {
        return P[method](args || {}).catch(function (e) {
          var err = new Error((e && e.message) || 'خطأ غير معروف');
          err.code = (e && e.code) || 'unknown';
          if (err.code === 'UNIMPLEMENTED' || /not implemented/i.test(err.message)) {
            err.code = 'unimplemented';
            err.message = 'هذه الميزة تحتاج تحديث التطبيق نفسه. اضغط زر التحديث ⟳ في الأعلى ثم ثبّت التحديث.';
          }
          throw err;
        });
      }
    };
    return;
  }

  /* ---------------------- الوضع التجريبي (متصفح فقط) ---------------------- */
  var timers = {};
  function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function fail(code, message) { var e = new Error(message); e.code = code; return e; }
  function thumb(c) {
    return 'data:image/svg+xml;utf8,' + encodeURIComponent(
      '<svg xmlns="http://www.w3.org/2000/svg" width="184" height="128"><rect width="184" height="128" fill="' + c + '"/>' +
      '<path d="M78 44l36 20-36 20z" fill="#fff" opacity=".85"/></svg>');
  }
  var mockLogin = { instagram: false, facebook: false };
  var mock = {
    loginStatus: function () { return Promise.resolve({ instagram: mockLogin.instagram, facebook: mockLogin.facebook }); },
    openLogin: function (a) { return wait(600).then(function () { mockLogin[a.site] = true; return { saved: true }; }); },
    logout: function (a) { mockLogin[a.site] = false; return Promise.resolve({}); },
    pickVideos: function (a) {
      if (a && a.kind === 'audio') return wait(300).then(function () { return { files: [{ uri: 'content://mock/m1', name: 'اغنية.mp3', size: 4e6, duration: 120, thumb: '', type: 'audio' }] }; });
      if (a && a.kind === 'visual') return wait(300).then(function () { return { files: [
        { uri: 'content://mock/v1', name: 'رحلة.mp4', size: 48e6, duration: 95, thumb: thumb('#0F766E'), type: 'video' },
        { uri: 'content://mock/i1', name: 'صورة.jpg', size: 2e6, duration: 0, thumb: thumb('#B45309'), type: 'image' }
      ] }; });
      return wait(400).then(function () {
        return { files: [
          { uri: 'content://mock/v1', name: 'رحلة العيد.mp4', size: 48e6, duration: 95, thumb: thumb('#0F766E') },
          { uri: 'content://mock/v2', name: 'VID_20261101.mp4', size: 12e6, duration: 22, thumb: thumb('#9333EA') }
        ] };
      });
    },
    localMix: function (a) { return mock.localProcess({ id: a.id, title: a.title, mode: 'mix' }); },
    localProcess: function (a) {
      var id = a.id, pct = 0, audio = a.mode === 'mp3';
      setTimeout(function () { fire('started', { id: id }); }, 50);
      timers[id] = setInterval(function () {
        pct += 12 + Math.random() * 10;
        if (pct >= 100) {
          clearInterval(timers[id]); delete timers[id];
          setTimeout(function () {
            fire('done', { id: id, uri: 'content://mock/out-' + id, name: (a.title || 'out') + (audio ? '.mp3' : '.mp4'), size: audio ? 3e6 : 9e6,
              mime: audio ? 'audio/mpeg' : 'video/mp4', folder: audio ? 'Music/Manzel' : 'Movies/Manzel', friendly: true });
          }, 200);
          return;
        }
        fire('progress', { id: id, percent: pct, speed: '8.5x', eta: -1, stage: 'processing' });
      }, 300);
      return wait(20).then(function () { return { queued: true }; });
    },
    sniff: function (a) {
      return wait(500).then(function () { return { mediaUrl: 'https://cdn.example.com/video/stream.m3u8', pageUrl: a.url, title: 'فيديو من الصفحة' }; });
    },
    analyze: function (a) {
      var u = (a.url || '').toLowerCase();
      return wait(900).then(function () {
        if (u.indexOf('needlogin') >= 0 && !mockLogin.instagram) throw fail('private', 'الفيديو خاص أو يحتاج تسجيل دخول.');
        if (u.indexOf('unsupportedpage') >= 0) throw fail('unsupported', 'الرابط غير مدعوم أو غير صحيح.');
        if (u.indexOf('private') >= 0) throw fail('private', 'الفيديو خاص أو يحتاج تسجيل دخول. التطبيق يحمّل الروابط العامة فقط.');
        if (u.indexOf('drm') >= 0) throw fail('drm', 'هذا المحتوى محمي بـ DRM ولا يمكن تحميله.');
        if (u.indexOf('bad') >= 0) throw fail('unsupported', 'الرابط غير مدعوم أو غير صحيح. تأكد أنه رابط فيديو عام.');
        if (u.indexOf('bot') >= 0) throw fail('extractor', 'الموقع غيّر طريقة العرض. اضغط «تحديث المحرك» من الإعدادات ثم أعد المحاولة.');
        var long_ = u.indexOf('long') >= 0;
        var small = u.indexOf('small') >= 0;
        var q = [{ id: 'best', label: 'أعلى جودة', detail: small ? '720p' : '1080p', fid: 'v1+a1', recode: false, size: 48e6 }];
        if (!small) q.push({ id: '1080', label: '1080', detail: '1080p', fid: 'v1+a1', recode: false, size: 48e6 });
        q.push({ id: '720', label: '720', detail: '720p', fid: 'v2+a1', recode: u.indexOf('recode') >= 0, size: 24e6 });
        q.push({ id: '480', label: '480', detail: '480p', fid: 'v3+a1', recode: false, size: 11e6 });
        q.push({ id: 'audio', label: 'صوت فقط MP3', detail: '', fid: 'audio', recode: false, size: 4e6 });
        return {
          title: 'فيديو تجريبي — ' + (a.url || '').replace(/^https?:\/\//, '').slice(0, 28),
          thumbnail: thumb('#4F46E5'), duration: long_ ? 245 : 38, uploader: 'قناة تجريبية',
          extractor: 'Mock', qualities: q
        };
      });
    },
    download: function (a) {
      var id = a.id, pct = 0, failIt = (a.url || '').toLowerCase().indexOf('fail') >= 0;
      setTimeout(function () { fire('started', { id: id }); }, 50);
      timers[id] = setInterval(function () {
        pct += 7 + Math.random() * 8;
        if (failIt && pct > 40) {
          clearInterval(timers[id]); delete timers[id];
          fire('failed', { id: id, code: 'network', message: 'مشكلة في الاتصال بالإنترنت. تأكد من الشبكة وأعد المحاولة.', detail: 'urlopen error timed out' });
          return;
        }
        if (pct >= 100) {
          clearInterval(timers[id]); delete timers[id];
          var audio = a.quality === 'audio';
          fire('progress', { id: id, percent: 100, speed: '', eta: 0, stage: 'saving' });
          setTimeout(function () {
            fire('done', {
              id: id, uri: 'content://mock/' + id, name: (a.title || 'video') + (audio ? '.mp3' : '.mp4'),
              size: audio ? 4e6 : 24e6, mime: audio ? 'audio/mpeg' : 'video/mp4',
              folder: audio ? 'Music/Manzel' : 'Movies/Manzel', friendly: a.url.indexOf('recode') < 0
            });
          }, 300);
          return;
        }
        fire('progress', {
          id: id, percent: pct, speed: (1.4 + Math.random()).toFixed(1) + 'MiB/s', eta: Math.round((100 - pct) / 12),
          stage: pct > 90 && a.recode ? 'recoding' : 'downloading'
        });
      }, 350);
      return wait(20).then(function () { return { queued: true }; });
    },
    cancel: function (a) {
      if (timers[a.id]) {
        clearInterval(timers[a.id]); delete timers[a.id];
        setTimeout(function () { fire('failed', { id: a.id, code: 'cancelled', message: 'تم الإلغاء', detail: '' }); }, 50);
      }
      return wait(10).then(function () { return {}; });
    },
    updateEngine: function () { return wait(1500).then(function () { return { status: 'updated', version: '2026.11.01', before: '2026.10.01' }; }); },
    appInfo: function () { return wait(30).then(function () { return { engineVersion: '2026.10.01 (تجريبي)', appVersionName: '1.0.0', appVersionCode: 10000, sdk: 0, updaterConfigured: true }; }); },
    getActive: function () { return wait(10).then(function () { return { active: [], finished: [] }; }); },
    ensurePermissions: function () { return wait(10).then(function () { return { granted: true }; }); },
    readClipboard: function () {
      if (navigator.clipboard && navigator.clipboard.readText) {
        return navigator.clipboard.readText().then(function (t) { return { text: t }; }, function () { return { text: '' }; });
      }
      return Promise.resolve({ text: '' });
    },
    openFile: function () { return Promise.resolve({}); },
    shareFile: function () { return Promise.resolve({}); },
    deleteFile: function () { return Promise.resolve({ deleted: true }); },
    makeStoryReady: function (a) {
      return wait(1200).then(function () {
        return { unchanged: false, uri: 'content://mock/story', name: (a.name || 'video').replace(/\.\w+$/, '') + ' (ستوري).mp4', size: 9e6, mime: 'video/mp4', folder: 'Movies/Manzel' };
      });
    },
    openTrimmer: function (a) { return wait(300).then(function () { return { start: a.start > 0 ? a.start : 10, end: a.end > 0 ? a.end : 40 }; }); },
    clearWebCache: function () { return Promise.resolve({}); },
    checkAppUpdate: function () {
      var want = /[?&]mockupdate=1/.test(location.search);
      return wait(500).then(function () {
        return want ? { available: true, configured: true, currentCode: 10000, currentName: '1.0.0', versionCode: 10001, versionName: '1.0.1', notes: 'تحسينات في المحرك' }
                    : { available: false, configured: true, currentCode: 10000, currentName: '1.0.0' };
      });
    },
    downloadAndInstallApk: function () {
      var p = 0;
      return new Promise(function (res) {
        var t = setInterval(function () {
          p += 20; fire('apkProgress', { percent: Math.min(p, 100) });
          if (p >= 100) { clearInterval(t); res({ status: 'installing' }); }
        }, 250);
      });
    }
  };

  window.Native = {
    isNative: false,
    on: on,
    call: function (method, args) {
      var fn = mock[method];
      return fn ? Promise.resolve().then(function () { return fn(args || {}); }) : Promise.reject(fail('unknown', 'غير مدعوم'));
    }
  };
})();
