/* DEMO ONLY - simulates the ESP8266 API so the real UI runs inside the website preview. */
(function (w) {
  'use strict';
  var T0 = performance.now();
  var mode = 'fast';           // fast | slow | silent
  var fakeHour = null;
  var _gh = Date.prototype.getHours;
  Date.prototype.getHours = function () { return fakeHour == null ? _gh.call(this) : fakeHour; };

  var st = {
    connected: false, upload: 0, dump: 0, backup: 0, sumFixed: false, sumOk: false,
    bat: 12.62, seq: 0, beats: [], lastOk: 0, rtt: 22, t: 0,
    job: { kind: 'none', state: 'idle', stage: '', pct: 0, done: 0, total: 0, msg: '' }, jobTimer: 0, jobPlan: null
  };
  var now = function () { return Math.round(performance.now() - T0); };

  setInterval(function () {
    if (!st.connected || mode === 'silent') return;
    var rtt = mode === 'slow' ? 170 + Math.random() * 60 : 18 + Math.random() * 14;
    st.seq++; st.lastOk = now(); st.rtt = Math.round(rtt);
    st.beats.push([st.seq, st.lastOk, st.rtt]);
    if (st.beats.length > 32) st.beats.shift();
  }, 118);

  function startJob(kind, plan) {
    st.job = { kind: kind, state: 'running', stage: plan[0].stage, pct: 0, done: 0, total: 0, msg: plan[0].msg };
    st.jobPlan = plan; st.jobStart = performance.now(); st.planIdx = 0; st.planT0 = performance.now();
  }
  setInterval(function () {
    var j = st.job;
    if (j.state !== 'running') return;
    var p = st.jobPlan[st.planIdx];
    var f = Math.min(1, (performance.now() - st.planT0) / p.ms);
    j.stage = p.stage; j.msg = p.msg; j.pct = Math.round(f * 100);
    j.total = 262144; j.done = Math.round(f * j.total);
    if (f >= 1) {
      if (++st.planIdx >= st.jobPlan.length) {
        j.state = 'done'; j.pct = 100;
        if (j.kind === 'dump') { st.dump = 262144; st.backup = st.backup || 262144; j.msg = 'ดูดไฟล์สำเร็จ'; }
        else { st.backup = st.backup || 262144; j.msg = j.kind === 'recovery' ? 'กู้ชีพกล่องสำเร็จ' : 'แฟลชสำเร็จ'; st.connected = false; setTimeout(function () { }, 0); }
      } else st.planT0 = performance.now();
    }
  }, 100);

  function json(o, code) {
    return new Response(JSON.stringify(o), { status: code || 200, headers: { 'Content-Type': 'application/json' } });
  }
  function err(code, msg) { return json({ ok: false, error: msg }, code); }
  function delay(v, ms) { return new Promise(function (r) { setTimeout(function () { r(v); }, ms); }); }

  var realFetch = w.fetch.bind(w);
  w.fetch = function (url, opts) {
    var u = String(url);
    if (u.indexOf('/api/') !== 0) return realFetch(url, opts);
    var path = u.split('?')[0], q = new URLSearchParams(u.split('?')[1] || '');
    var m = ((opts && opts.method) || 'GET').toUpperCase();
    var age = st.lastOk ? now() - st.lastOk : 99999;

    if (path === '/api/status') return delay(json({
      ver: '4.1.0-demo', uptime: Math.round(now() / 1000), heap: 31000, now: now(),
      link: { ecu: st.connected, rtt: st.rtt, age: age, ok: st.seq, err: 0, live: true, id: st.connected ? '4D4F544F52424F59' : '' },
      job: st.job, files: { upload: st.upload, dump: st.dump, backup: st.backup, free: 1200000 }
    }), 25);

    if (path === '/api/live') {
      var since = parseInt(q.get('since') || '0', 10);
      var o = { now: now(), seq: st.seq, rtt: st.rtt, age: age, ecu: st.connected };
      if (st.connected) {
        var tt = now() / 1000;
        var live = mode !== 'silent';
        o.rpm = live ? 1380 + Math.sin(tt * 0.8) * 140 + Math.sin(tt * 3.1) * 25 : 0;
        o.tps = 2.4 + Math.max(0, Math.sin(tt * 0.4)) * 3; o.bat = st.bat; o.ect = 84 + Math.sin(tt * 0.1) * 2;
        o.o2 = 0.45 + Math.sin(tt * 2.3) * 0.35; o.ign = 12 + Math.sin(tt) * 1.2; o.inj = 2.1 + Math.sin(tt * 0.8) * 0.15;
      }
      o.beats = st.beats.filter(function (b) { return b[0] > since; }).map(function (b) { return [b[1], b[2]]; });
      return delay(json(o), 20);
    }
    if (m === 'POST') {
      if (path === '/api/connect') return delay(json({ ok: true }), 700).then(function (r) { st.connected = true; st.lastOk = now(); return r; });
      if (path === '/api/livemode') return json({ ok: true });
      if (path === '/api/upload') {
        var f = opts && opts.body && opts.body.get && opts.body.get('file');
        st.upload = f ? f.size : 262144; st.sumOk = false; st.sumFixed = false;
        return delay(json({ ok: true, size: st.upload, sizeKB: Math.round(st.upload / 1024) }), 400);
      }
      if (path === '/api/checksum') {
        var fixed = false;
        if (q.get('mode') === 'fix' && !st.sumFixed) { st.sumFixed = true; fixed = true; }
        st.sumOk = st.sumFixed || q.get('mode') !== 'fix' ? st.sumFixed : true;
        return delay(json({ ok: true, size: st.upload, sizeKB: st.upload / 1024, sizeOk: true, valid: st.sumFixed, valid16: st.sumFixed, valid32: false, algo: st.sumFixed ? 'SUM16' : 'none', fixed: fixed, stored: 0 }), 500);
      }
      if (path === '/api/dump/start') {
        if (!st.connected) return err(503, 'ยังไม่ได้เชื่อมต่อ ECU');
        startJob('dump', [{ stage: 'dump', msg: 'กำลังดูดไฟล์ Flash', ms: 9000 }]); return json({ ok: true });
      }
      if (path === '/api/flash/start') {
        if (st.bat <= 11.5) return err(412, 'แบตเตอรี่วิกฤต ห้ามแฟลช');
        if (!st.connected) return err(503, 'ยังไม่ได้เชื่อมต่อ ECU');
        var rec = q.get('recovery') === '1';
        var plan = [];
        if (!rec && !st.backup) plan.push({ stage: 'backup', msg: 'สำรองไฟล์เดิม /backup_orig.bin', ms: 5000 });
        plan.push({ stage: 'erase', msg: 'กำลังลบแฟลช (รอสักครู่ ห้ามถอดไฟ)', ms: 1800 });
        plan.push({ stage: 'write', msg: rec ? 'Recovery: เขียนบล็อก 64 ไบต์ (Safe-Speed)' : 'กำลังแฟลชลงกล่อง', ms: 12000 });
        startJob(rec ? 'recovery' : 'flash', plan); return json({ ok: true });
      }
      if (path === '/api/abort') { if (st.job.state === 'running') { st.job.state = 'aborted'; st.job.msg = 'ยกเลิกแล้ว'; } return json({ ok: true }); }
      if (path === '/api/dtc/clear') return delay(json({ ok: true }), 300);
    }
    if (path === '/api/dtc') return delay(json({ ok: true, codes: [{ code: 12, active: false }, { code: 21, active: true }] }), 350);
    if (path === '/api/download') return Promise.resolve(new Response(new Blob([new Uint8Array(1024)])));
    return Promise.resolve(err(404, 'not found'));
  };

  /* control channel from the host page */
  w.addEventListener('message', function (e) {
    var d = e.data || {};
    if (d.mb !== 'demo') return;
    var G = w.MOTORBOY && MOTORBOY.PROJECT && MOTORBOY.PROJECT.GARAGE;
    if (d.k === 'mode') mode = d.v;
    if (d.k === 'bat') st.bat = d.v;
    if (d.k === 'phone' && G) G.setPhoneBattery(d.v, false);
    if (d.k === 'night') { fakeHour = d.v ? 23 : null; if (G) G.setCue('clock', d.v ? 'night' : 'idle'); }
  });
})(window);
