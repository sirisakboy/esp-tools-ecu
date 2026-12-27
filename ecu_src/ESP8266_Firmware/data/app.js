/* MotorBoy ECU Garage - application logic (talks to the ESP8266 API) */
(function (w, d) {
  'use strict';
  var G = w.MOTORBOY.PROJECT.GARAGE;
  G.init();

  var $ = function (id) { return d.getElementById(id); };
  var SIZES = [32, 48, 64, 96, 128, 192, 256, 384];
  var S = {
    connected: false, fileSize: 0, fileOk: false, sumOk: false, firstStatus: true,
    job: { state: 'idle', kind: 'none', pct: 0, stage: '', msg: '' }, prevJob: null,
    files: { upload: 0, dump: 0, backup: 0 }, carV: null, linkFails: 0, seq: 0,
    showJobUntil: 0, native: G.isNative(), busyBtn: {}
  };

  /* ------------------------------------------------------------------ api */
  function lock() { $('lock').hidden = false; $('app').hidden = true; G.setLink('lost'); }
  function api(path, opts) {
    opts = opts || {};
    opts.headers = Object.assign({ 'X-MotorBoy-App': G.token() }, opts.headers || {});
    return fetch(path, opts).then(function (r) {
      if (r.status === 403) { lock(); throw new Error('forbidden'); }
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok) { var e = new Error(j.error || ('HTTP ' + r.status)); e.data = j; throw e; }
        return j;
      });
    });
  }
  function post(path, body) { return api(path, { method: 'POST', body: body }); }
  function fail(e) { G.haptic('warn'); G.toast(e && e.message ? e.message : 'เกิดข้อผิดพลาด'); }
  function withBusy(btn, fn) {
    if (btn.dataset.busy) return;
    btn.dataset.busy = '1'; btn.disabled = true;
    Promise.resolve().then(fn).catch(fail).then(function () { delete btn.dataset.busy; refresh(); });
  }

  /* ------------------------------------------------------------ hold button */
  function hold(btn, ms, fn) {
    var t0 = 0, raf = 0, on = false;
    function stop() { on = false; cancelAnimationFrame(raf); btn.style.setProperty('--hold', 0); }
    function loop() {
      if (!on) return;
      var p = Math.min(1, (performance.now() - t0) / ms);
      btn.style.setProperty('--hold', p);
      if (p >= 1) { on = false; G.haptic('ok'); fn(); setTimeout(function () { btn.style.setProperty('--hold', 0); }, 200); return; }
      raf = requestAnimationFrame(loop);
    }
    function start() { if (btn.disabled || on) return; on = true; t0 = performance.now(); G.haptic('hold'); loop(); }
    function cancel() { if (on) { stop(); G.toast('กดค้างต่อเนื่องเพื่อยืนยัน'); } }
    btn.addEventListener('pointerdown', start);
    ['pointerup', 'pointerleave', 'pointercancel'].forEach(function (e) { btn.addEventListener(e, cancel); });
    btn.addEventListener('keydown', function (e) { if ((e.key === 'Enter' || e.key === ' ') && !e.repeat) { e.preventDefault(); start(); } });
    btn.addEventListener('keyup', cancel);
    btn.addEventListener('contextmenu', function (e) { e.preventDefault(); });
  }

  /* ----------------------------------------------------------- rendering */
  function setTile(id, v, digits, stale) {
    var t = $(id);
    t.classList.toggle('is-stale', stale || v == null);
    t.querySelector('.v').textContent = v == null ? '—' : Number(v).toFixed(digits);
  }
  function critical() { return S.carV != null && S.carV <= G.config.CAR_CRIT_V; }
  function running() { return S.job.state === 'running'; }

  function refresh() {
    var run = running() || S.otaRunning;
    $('btn-connect').disabled = run || !!$('btn-connect').dataset.busy;
    $('btn-dump').disabled = run || !S.connected || !!$('btn-dump').dataset.busy;
    $('btn-pick').disabled = run;
    $('btn-checksum').disabled = run || !S.fileOk || !!$('btn-checksum').dataset.busy;
    $('btn-flash').disabled = run || !(S.connected && S.fileOk && S.sumOk) || critical();
    $('btn-recovery').disabled = run || !(S.connected && S.files.backup > 0) || critical();
    $('btn-save-dump').disabled = !(S.files.dump > 0);
    $('btn-save-backup').disabled = !(S.files.backup > 0);
    $('btn-save-upload').disabled = !(S.files.upload > 0);
    $('btn-dtc').disabled = run || !S.connected;
    $('btn-dtc-clear').disabled = run || !S.connected;
    $('btn-connect').textContent = S.connected ? 'เชื่อมต่อแล้ว ✓' : 'เชื่อมต่อกล่อง';
    $('flash-note').textContent = critical() ? 'แบตรถวิกฤต — ห้ามแฟลช' : (S.sumOk ? 'Checksum ผ่านแล้ว พร้อมแฟลช' : '');
    $('rec-note').textContent = S.files.backup > 0
      ? 'พบ /backup_orig.bin (' + Math.round(S.files.backup / 1024) + ' KB) — Recovery เขียนกลับด้วยบล็อก 64 ไบต์ (Safe-Speed)'
      : 'ยังไม่มีไฟล์สำรอง — ดูดไฟล์จากกล่องก่อนแฟลชครั้งแรก';

    var steps = { s1: S.connected, s2: S.files.dump > 0 || S.files.backup > 0, s3: S.fileOk, s4: S.sumOk, s5: false };
    var now = !S.connected ? 's1' : (!S.fileOk ? 's3' : (!S.sumOk ? 's4' : 's5'));
    Object.keys(steps).forEach(function (k) {
      $(k).classList.toggle('is-done', !!steps[k]);
      $(k).classList.toggle('is-now', k === now);
    });

    var b = null;
    if (!run) {
      if (!S.connected) b = 'btn-connect';
      else if (!S.fileOk) b = 'btn-pick';
      else if (!S.sumOk) b = 'btn-checksum';
      else if (!critical()) b = 'btn-flash';
    }
    G.beacon(b);
    G.guard();
  }

  G.hintProvider = function () {
    if (running()) return 'กำลังทำงาน ห้ามถอดไฟหรือปิดแอป';
    if (!S.connected) return 'เริ่มจากกด "เชื่อมต่อกล่อง"';
    if (critical()) return 'แบตรถต่ำเกินไป ชาร์จก่อนแล้วค่อยแฟลช';
    if (!S.files.backup) return 'แนะนำให้ดูดไฟล์เดิมเก็บไว้ก่อนแฟลช';
    if (!S.fileOk) return 'เลือกไฟล์ .BIN ที่จะแฟลช';
    if (!S.sumOk) return 'กด "ตรวจเช็ก/ซ่อม Checksum" ก่อน';
    return 'พร้อมแล้ว กดค้างที่ "แฟลชลงกล่อง"';
  };

  function renderJob(on, pct, stage, msg) {
    $('job').classList.toggle('is-on', on);
    if (!on) return;
    G.progress(pct, stage);
    $('job-pct').textContent = pct + '%';
    $('job-msg').textContent = msg || '';
    $('btn-abort').disabled = !running();
  }

  /* ------------------------------------------------------------- polling */
  var statusBusy = false, liveBusy = false;
  function pollStatus() {
    if (statusBusy) return;
    statusBusy = true;
    api('/api/status').then(function (s) {
      S.linkFails = 0;
      S.connected = !!s.link.ecu;
      S.files = s.files;
      $('ecu-id').textContent = s.link.id ? 'ECU ' + s.link.id : '—';
      G.setLink(s.link.ecu && s.link.age < 2500 ? 'ok' : 'seek');

      var j = s.job, prev = S.prevJob;
      S.job = j;
      if (S.firstStatus) {
        S.firstStatus = false;
        if (s.files.upload && SIZES.indexOf(s.files.upload / 1024) >= 0) { S.fileSize = s.files.upload; S.fileOk = true; noteFile(); quietCheck(); }
      }
      if (prev && prev.state === 'running' && j.state !== 'running') onJobEnd(j);
      S.prevJob = j;
      var showing = running() || Date.now() < S.showJobUntil;
      if (!S.otaRunning) renderJob(showing, j.pct, j.stage || j.kind, j.msg);
      refresh();
    }).catch(function (e) {
      if (e.message === 'forbidden') return;
      if (++S.linkFails >= 3) G.setLink('lost');
    }).then(function () { statusBusy = false; });
  }

  function pollLive() {
    if (liveBusy || $('app').hidden) return;
    liveBusy = true;
    api('/api/live?since=' + S.seq).then(function (l) {
      S.seq = l.seq;
      if (G.heartbeat && l.beats && l.beats.length) G.heartbeat.feed(l.now, l.beats);
      var stale = !l.ecu || l.age > 2500;
      $('rpm').textContent = l.rpm != null && !stale ? Math.round(l.rpm) : '—';
      setTile('t-tps', l.tps, 1, stale); setTile('t-bat', l.bat, 1, stale); setTile('t-ect', l.ect, 0, stale);
      setTile('t-o2', l.o2, 2, stale); setTile('t-ign', l.ign, 1, stale); setTile('t-inj', l.inj, 2, stale);
      S.carV = (l.bat != null && !stale) ? l.bat : null;
      G.setCarVoltage(S.carV);
      var txt = stale ? 'กล่องเงียบ' : (l.rtt > 150 ? 'ตอบช้า ' + l.rtt + ' ms' : 'ตอบไว ' + l.rtt + ' ms');
      $('pulse-text').textContent = txt;
    }).catch(function () { /* status poll handles link cue */ }).then(function () { liveBusy = false; });
  }

  function onJobEnd(j) {
    S.showJobUntil = Date.now() + 8000;
    if (j.state === 'done') {
      G.haptic('tick100');
      G.toast(j.msg || 'เสร็จสิ้น');
      if (j.kind === 'dump') post('/api/livemode?on=1').catch(function () {});
      else setTimeout(function () { post('/api/connect').catch(function () {}); }, 4500);
    } else {
      G.haptic('fail');
      G.toast(j.msg || (j.state === 'aborted' ? 'ยกเลิกแล้ว' : 'ล้มเหลว'));
      if (j.kind === 'dump') post('/api/livemode?on=1').catch(function () {});
    }
  }

  /* ------------------------------------------------------------- actions */
  $('btn-connect').onclick = function () {
    withBusy(this, function () {
      G.setLink('seek');
      return post('/api/connect').then(function () { G.haptic('ok'); G.toast('เชื่อมต่อ ECU แล้ว'); });
    });
  };

  $('btn-dump').onclick = function () {
    withBusy(this, function () {
      return post('/api/dump/start').then(function () { S.showJobUntil = Date.now() + 8000; G.resetProgress(); G.toast('เริ่มดูดไฟล์ Flash'); });
    });
  };

  $('btn-pick').onclick = function () { $('file-input').click(); };
  $('file-input').onchange = function () {
    var f = this.files && this.files[0];
    this.value = '';
    if (!f) return;
    var kb = f.size / 1024;
    if (SIZES.indexOf(kb) < 0) { G.haptic('warn'); G.toast('ขนาด ' + Math.round(kb) + ' KB ไม่รองรับ (32–384 KB)'); return; }
    var fd = new FormData();
    fd.append('file', f, 'upload.bin');
    $('file-note').textContent = 'กำลังอัปโหลด ' + f.name + ' …';
    api('/api/upload', { method: 'POST', body: fd }).then(function (r) {
      S.fileSize = r.size; S.fileOk = true; S.sumOk = false;
      $('sum-note').textContent = '';
      $('file-note').textContent = f.name + ' · ' + r.sizeKB + ' KB (Auto-Detect)';
      G.haptic('ok'); G.toast('รับไฟล์ ' + r.sizeKB + ' KB แล้ว ตรวจ Checksum ต่อได้เลย');
      refresh();
    }).catch(function (e) { S.fileOk = false; S.sumOk = false; $('file-note').textContent = 'อัปโหลดไม่สำเร็จ'; fail(e); refresh(); });
  };
  function noteFile() { $('file-note').textContent = 'ไฟล์ในกล่อง ' + Math.round(S.fileSize / 1024) + ' KB'; }

  function sumText(r) {
    var a = r.algo === 'none' ? '' : ' (' + r.algo + ')';
    return r.valid ? (r.fixed ? 'ซ่อม Checksum' + a + ' แล้ว ผ่านการตรวจ' : 'Checksum' + a + ' ผ่านอยู่แล้ว') : 'Checksum ยังไม่ผ่าน';
  }
  function quietCheck() {
    post('/api/checksum?mode=check').then(function (r) { S.sumOk = !!r.valid; $('sum-note').textContent = sumText(r); refresh(); }).catch(function () {});
  }
  $('btn-checksum').onclick = function () {
    withBusy(this, function () {
      return post('/api/checksum?mode=fix&algo=auto').then(function (r) {
        S.sumOk = !!r.valid;
        $('sum-note').textContent = sumText(r);
        G.haptic(r.valid ? 'ok' : 'warn');
        G.toast(sumText(r));
      });
    });
  };

  hold($('btn-flash'), 900, function () {
    post('/api/flash/start').then(function () { S.showJobUntil = Date.now() + 8000; G.resetProgress(); G.toast('เริ่มแฟลช ห้ามถอดไฟ'); pollStatus(); }).catch(fail);
  });
  hold($('btn-recovery'), 1200, function () {
    post('/api/flash/start?recovery=1').then(function () { S.showJobUntil = Date.now() + 8000; G.resetProgress(); G.toast('เริ่มกู้ชีพกล่อง (Safe-Speed)'); pollStatus(); }).catch(fail);
  });
  $('btn-abort').onclick = function () { post('/api/abort').then(function () { G.toast('ส่งคำสั่งยกเลิกแล้ว'); }).catch(fail); };

  function saveFile(which) {
    var path = '/api/download?f=' + which, name = 'motorboy_' + which + '.bin';
    var n = w.MotorBoyNative;
    if (n && n.download) { n.download(path, name); G.toast('กำลังบันทึก ' + name); return; }
    fetch(path, { headers: { 'X-MotorBoy-App': G.token() } }).then(function (r) { return r.blob(); }).then(function (b) {
      var a = d.createElement('a'); a.href = URL.createObjectURL(b); a.download = name; d.body.appendChild(a); a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
    }).catch(fail);
  }
  $('btn-save-dump').onclick = function () { saveFile('dump'); };
  $('btn-save-backup').onclick = function () { saveFile('backup'); };
  $('btn-save-upload').onclick = function () { saveFile('upload'); };

  $('btn-dtc').onclick = function () {
    withBusy(this, function () {
      return api('/api/dtc').then(function (r) {
        var ul = $('dtc-list'); ul.innerHTML = '';
        if (!r.codes.length) { G.toast('ไม่พบรหัสข้อผิดพลาด'); return; }
        r.codes.forEach(function (c) {
          var li = d.createElement('li');
          li.innerHTML = '<span class="mb-mono">DTC ' + c.code + '</span><span class="' + (c.active ? 'on' : '') + '">' + (c.active ? 'ปัจจุบัน' : 'ประวัติ') + '</span>';
          ul.appendChild(li);
        });
        G.toast('พบ ' + r.codes.length + ' รหัส');
      });
    });
  };
  $('btn-dtc-clear').onclick = function () {
    withBusy(this, function () {
      return post('/api/dtc/clear').then(function () { $('dtc-list').innerHTML = ''; G.haptic('ok'); G.toast('ลบ DTC แล้ว'); });
    });
  };

  /* ----------------------------------------------------- Dual-OTA (native) */
  function otaInfo() {
    try { return JSON.parse(w.MotorBoyNative.otaInfo()); } catch (e) { return null; }
  }
  function otaRender(i) {
    if (!i) return;
    var parts = [];
    if (!i.enabled) parts.push('ยังไม่ได้ตั้งค่า URL อัปเดต (MB_OTA_URL)');
    else if (i.version) parts.push('เวอร์ชันที่โหลดไว้: ' + i.version);
    if (i.fwReady) parts.push('Firmware พร้อม');
    if (i.fsReady) parts.push('UI พร้อม');
    $('ota-note').textContent = parts.join(' · ') || 'ยังไม่มีไฟล์อัปเดต';
    $('btn-ota-check').disabled = !i.enabled || S.otaRunning;
    $('btn-ota-push').disabled = !(i.fwReady || i.fsReady) || S.otaRunning || running();
  }
  if (S.native) {
    $('ota-card').hidden = false;
    otaRender(otaInfo());
    $('btn-ota-check').onclick = function () { S.otaRunning = true; G.resetProgress(); w.MotorBoyNative.otaCheck(); otaRender(otaInfo()); };
    $('btn-ota-push').onclick = function () { S.otaRunning = true; G.resetProgress(); w.MotorBoyNative.otaPush(); otaRender(otaInfo()); };
    G.on('native:ota', function (e) {
      if (!e) return;
      if (e.phase === 'error' || e.phase === 'done') {
        S.otaRunning = false; S.showJobUntil = Date.now() + 6000;
        renderJob(true, e.phase === 'done' ? 100 : (e.pct || 0), 'ota-end', e.msg);
        G.haptic(e.phase === 'done' ? 'tick100' : 'fail'); G.toast(e.msg);
      } else {
        S.otaRunning = true; renderJob(true, e.pct || 0, 'ota-' + e.phase, e.msg);
      }
      otaRender(otaInfo()); refresh();
    });
  }

  /* ---------------------------------------------------------------- boot */
  G.attachHeartbeat($('pulse-canvas'), $('pulse'));
  G.setLink('idle');
  refresh();
  pollStatus();
  setInterval(pollStatus, 500);
  setInterval(pollLive, 260);
})(window, document);
