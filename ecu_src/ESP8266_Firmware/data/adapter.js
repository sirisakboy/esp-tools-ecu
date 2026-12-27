/* ==========================================================================
   MotorBoy GARAGE  --  L2 ADAPTER
   Namespace: MOTORBOY.PROJECT.GARAGE
   - One Face Rule (#motorboy exists exactly once)
   - Universal Guard (NEVER_BLOCK, 48px assistant dodge @100px, 3000ms toast)
   - Calm Technology cue dots (7px): clock / car battery / phone battery / link
   - Sequential Action Beacon
   - Tactile progress + micro-haptics (25 / 50 / 75 / 100)
   - K-Line Heartbeat waveform (driven by REAL ECU answer timing)
   ========================================================================== */
(function (w, d) {
  'use strict';
  var MB = (w.MOTORBOY = w.MOTORBOY || {});
  MB.PROJECT = MB.PROJECT || {};
  if (MB.PROJECT.GARAGE) return;
  var G = (MB.PROJECT.GARAGE = {});

  var CFG = {
    NEVER_BLOCK: ['[data-never-block]'],
    ASSIST_SIZE: 48,
    DODGE_PX: 100,
    TOAST_MS: 3000,
    CAR_READY_V: 12.1,
    CAR_CRIT_V: 11.5,
    PHONE_READY: 35,
    PHONE_CRIT: 15,
    NIGHT_FROM: 23,
    NIGHT_TO: 5
  };
  G.config = CFG;

  /* ---------------------------------------------------------------- events */
  var handlers = {};
  G.on = function (n, f) { (handlers[n] = handlers[n] || []).push(f); };
  G.emit = function (n, p) { (handlers[n] || []).forEach(function (f) { try { f(p); } catch (e) { /* isolate */ } }); };

  /* --------------------------------------------------------- One Face Rule */
  function oneFace() {
    var all = d.querySelectorAll('#motorboy');
    for (var i = 1; i < all.length; i++) all[i].parentNode.removeChild(all[i]);
    var el = all[0];
    if (!el) { el = d.createElement('div'); el.id = 'motorboy'; d.body.appendChild(el); }
    return el;
  }
  G.root = null;

  /* ---------------------------------------------------------------- native */
  var N = function () { return w.MotorBoyNative || null; };
  G.token = function () { var n = N(); try { return n && n.token ? n.token() : ''; } catch (e) { return ''; } };
  G.isNative = function () { return !!N(); };

  /* ---------------------------------------------------------------- haptics */
  var PATTERNS = {
    tick25: [18], tick50: [18, 50, 18], tick75: [18, 50, 18, 50, 18],
    tick100: [140], ok: [30], warn: [40, 60, 40], fail: [200, 80, 200], hold: [12]
  };
  G.haptic = function (name) {
    var p = PATTERNS[name] || PATTERNS.ok;
    try {
      var n = N();
      if (n && n.vibrate) n.vibrate(p.join(','));
      else if (w.navigator && navigator.vibrate) navigator.vibrate(p);
    } catch (e) { /* ignore */ }
  };

  /* ---------------------------------------------------------- cue strip */
  var cues = {};
  var cueText = {
    clock: { idle: 'เวลาปกติ', night: 'ดึกแล้ว ระวังความล้า' },
    car: { idle: 'ยังไม่มีข้อมูลแบตรถ', ok: 'แบตรถพร้อม', warn: 'แบตรถเริ่มต่ำ', crit: 'แบตรถวิกฤต ห้ามแฟลช' },
    phone: { idle: 'ยังไม่ทราบแบตมือถือ', ok: 'แบตมือถือพร้อม', warn: 'แบตมือถือเริ่มต่ำ', crit: 'แบตมือถือวิกฤต' },
    link: { idle: 'ยังไม่เชื่อมต่อ', seek: 'กำลังจับสัญญาณ', ok: 'ท่อข้อมูลเสถียร', lost: 'สัญญาณหลุด' }
  };
  function buildCues() {
    var bar = d.createElement('div');
    bar.className = 'mb-cues';
    bar.setAttribute('role', 'status');
    ['clock', 'car', 'phone', 'link'].forEach(function (k) {
      var c = d.createElement('i');
      c.className = 'mb-cue';
      c.dataset.cue = k;
      c.dataset.state = 'idle';
      bar.appendChild(c);
      cues[k] = c;
    });
    d.body.appendChild(bar);
  }
  var cueState = {};
  function setCue(name, state, textKey) {
    var c = cues[name];
    if (!c) return;
    var vis = state === 'lost' ? 'warn' : state;
    cueState[name] = textKey || state;
    if (c.dataset.state !== vis) c.dataset.state = vis;
    var t = (cueText[name] && cueText[name][textKey || state]) || '';
    c.setAttribute('aria-label', t);
    c.title = t;
  }
  G.setCue = setCue;

  function tickClock() {
    var h = new Date().getHours();
    var night = h >= CFG.NIGHT_FROM || h < CFG.NIGHT_TO;
    setCue('clock', night ? 'night' : 'idle');
  }
  G.setCarVoltage = function (v) {
    if (v == null || isNaN(v)) return setCue('car', 'idle');
    G.carVoltage = v;
    setCue('car', v <= CFG.CAR_CRIT_V ? 'crit' : (v > CFG.CAR_READY_V ? 'ok' : 'warn'));
    G.carBlocked = v <= CFG.CAR_CRIT_V;
  };
  G.setPhoneBattery = function (pct, charging) {
    if (pct == null || isNaN(pct)) return setCue('phone', 'idle');
    G.phonePct = pct;
    setCue('phone', pct > CFG.PHONE_READY ? 'ok' : (pct > CFG.PHONE_CRIT ? 'warn' : 'crit'));
  };
  G.setLink = function (s) { setCue('link', s === 'seek' ? 'seek' : s, s); };

  G.cueSummary = function () {
    var out = [];
    if (cueState.car === 'crit') out.push('แบตรถวิกฤต ห้ามแฟลช');
    else if (cueState.car === 'warn') out.push('แบตรถเริ่มต่ำ');
    if (cueState.phone === 'crit') out.push('แบตมือถือวิกฤต');
    if (cueState.clock === 'night') out.push('ดึกแล้ว พักสายตาสักครู่');
    return out.join(' / ');
  };

  function phoneBatteryFallback() {
    if (N() || !navigator.getBattery) return;
    navigator.getBattery().then(function (b) {
      var up = function () { G.setPhoneBattery(Math.round(b.level * 100), b.charging); };
      up();
      b.addEventListener('levelchange', up);
      b.addEventListener('chargingchange', up);
    }).catch(function () { /* unsupported */ });
  }

  /* ---------------------------------------------------- Universal Guard */
  function nbRects() {
    var out = [];
    CFG.NEVER_BLOCK.forEach(function (sel) {
      d.querySelectorAll(sel).forEach(function (el) {
        if (el.offsetParent === null && getComputedStyle(el).position !== 'fixed') return;
        var r = el.getBoundingClientRect();
        if (r.width < 1 || r.height < 1) return;
        if (r.bottom < -100 || r.top > w.innerHeight + 100) return;
        out.push(r);
      });
    });
    return out;
  }
  function gap(a, b) {
    var dx = Math.max(b.left - a.right, a.left - b.right, 0);
    var dy = Math.max(b.top - a.bottom, a.top - b.bottom, 0);
    return Math.sqrt(dx * dx + dy * dy);
  }
  function box(x, y, s) { return { left: x, top: y, right: x + s, bottom: y + s }; }
  function minGap(r, list) {
    var m = 9999;
    for (var i = 0; i < list.length; i++) { var g = gap(r, list[i]); if (g < m) m = g; }
    return m;
  }
  function overlapArea(a, b) {
    var x = Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left));
    var y = Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
    return x * y;
  }

  var assist, assistPos = { x: -1, y: -1 };
  function guardAssistant() {
    if (!assist) return;
    var S = CFG.ASSIST_SIZE, M = 8, vw = w.innerWidth, vh = w.innerHeight;
    var rects = nbRects();
    if (assistPos.x >= 0 && !assist.classList.contains('is-tucked') && minGap(box(assistPos.x, assistPos.y, S), rects) >= CFG.DODGE_PX) return;
    var best = null, bestScore = -1e9, step = 24;
    var px = assistPos.x >= 0 ? assistPos.x : vw - S - M;
    var py = assistPos.y >= 0 ? assistPos.y : vh - S - 88;
    for (var x = M; x <= vw - S - M; x += step) {
      for (var y = 32; y <= vh - S - M; y += step) {
        var g = minGap(box(x, y, S), rects);
        var near = Math.abs(x - px) + Math.abs(y - py);
        var edge = (vw - S - x) * 0.25 + (vh - S - y) * 0.1;
        var score = g >= CFG.DODGE_PX ? 5000 - near - edge : g;
        if (score > bestScore) { bestScore = score; best = { x: x, y: y, g: g }; }
      }
    }
    if (!best) return;
    var tucked = false;
    if (best.g < CFG.DODGE_PX) {
      // no clean spot: tuck against the right edge where it is least intrusive
      var bx = vw - S - 4, by = best.y, bg = -1;
      for (var yy = 32; yy <= vh - S - M; yy += step) {
        var gg = minGap(box(bx + 26, yy, S), rects);
        if (gg > bg) { bg = gg; by = yy; }
      }
      best = { x: bx, y: by };
      tucked = true;
    }
    assistPos = best;
    assist.style.left = best.x + 'px';
    assist.style.top = best.y + 'px';
    assist.classList.toggle('is-tucked', tucked);
  }

  var guardQueued = false, guardLast = 0;
  function queueGuard() {
    if (guardQueued) return;
    guardQueued = true;
    w.requestAnimationFrame(function () {
      guardQueued = false;
      var now = Date.now();
      if (now - guardLast < 120) { setTimeout(queueGuard, 130); return; }
      guardLast = now;
      guardAssistant();
    });
  }
  G.guard = queueGuard;

  function buildAssistant() {
    assist = d.createElement('button');
    assist.className = 'mb-assist';
    assist.type = 'button';
    assist.setAttribute('aria-label', 'ผู้ช่วย');
    assist.textContent = '?';
    assist.style.left = (w.innerWidth - 56) + 'px';
    assist.style.top = (w.innerHeight - 136) + 'px';
    assistPos = { x: w.innerWidth - 56, y: w.innerHeight - 136 };
    assist.addEventListener('click', function () {
      G.haptic('hold');
      var hint = G.hintProvider ? G.hintProvider() : '';
      var cue = G.cueSummary();
      G.toast(cue ? (hint + ' (' + cue + ')') : hint);
    });
    d.body.appendChild(assist);
  }

  /* ----------------------------------------------------------------- toast */
  var toastEl, toastTimer;
  G.toast = function (text, ms) {
    if (!text) return;
    if (!toastEl) {
      toastEl = d.createElement('div');
      toastEl.className = 'mb-toast';
      toastEl.setAttribute('role', 'status');
      d.body.appendChild(toastEl);
    }
    toastEl.textContent = String(text).split(/[\n]/)[0];
    toastEl.classList.remove('is-bottom');
    var rects = nbRects();
    var r = toastEl.getBoundingClientRect();
    var topOverlap = 0;
    var top = box(r.left, 28, 1); top.right = r.right; top.bottom = 28 + r.height;
    rects.forEach(function (x) { topOverlap += overlapArea(top, x); });
    if (topOverlap > 0) {
      var bot = { left: r.left, right: r.right, top: w.innerHeight - 24 - r.height, bottom: w.innerHeight - 24 };
      var botOverlap = 0;
      rects.forEach(function (x) { botOverlap += overlapArea(bot, x); });
      if (botOverlap < topOverlap) toastEl.classList.add('is-bottom');
    }
    void toastEl.offsetWidth;
    toastEl.classList.add('is-on');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toastEl.classList.remove('is-on'); }, ms || CFG.TOAST_MS);
  };

  /* ---------------------------------------------------- Sequential Beacon */
  var beaconEl = null;
  G.beacon = function (id) {
    var next = id ? d.getElementById(id) : null;
    if (next === beaconEl) return;
    if (beaconEl) beaconEl.classList.remove('mb-beacon');
    beaconEl = next;
    if (beaconEl && !beaconEl.disabled) beaconEl.classList.add('mb-beacon');
  };

  /* --------------------------------------------- Tactile progress (haptic) */
  var SPEEDS = ['1.8s', '1.3s', '0.9s', '0.55s', '0.35s'];
  var lastPct = 0, lastStage = '', level = 0;
  G.progress = function (pct, stage) {
    var bar = d.getElementById('mb-bar');
    var wrap = d.getElementById('mb-barwrap');
    var marks = d.querySelectorAll('#mb-marks span');
    if (stage !== lastStage || pct < lastPct) { lastPct = 0; level = 0; lastStage = stage; marks.forEach(function (m) { m.classList.remove('on'); }); }
    if (bar) bar.style.width = Math.max(0, Math.min(100, pct)) + '%';
    [25, 50, 75, 100].forEach(function (t, i) {
      if (lastPct < t && pct >= t) {
        level = i + 1;
        if (marks[i]) marks[i].classList.add('on');
        if (wrap) {
          wrap.style.setProperty('--mb-pulse-speed', SPEEDS[level]);
          wrap.classList.remove('is-cross');
          void wrap.offsetWidth;
          wrap.classList.add('is-cross');
        }
        G.haptic('tick' + t);
        G.emit('milestone', { pct: t, stage: stage });
      }
    });
    lastPct = pct;
  };
  G.resetProgress = function () { lastPct = 0; level = 0; lastStage = ''; };

  /* ---------------------------------------------- K-Line Heartbeat (signature)
     Each spike = one REAL answer from the ECU (timestamps come from the ESP).
     Silent ECU  -> perfectly flat line.
     Fast ECU    -> tall, evenly spaced beats.  Slow ECU -> short violet beats. */
  function Heartbeat(canvas, host) {
    var ctx = canvas.getContext('2d');
    var W = 0, H = 0, WINDOW = 3200, SILENT_MS = 1500;
    var shapes = [], offset = null, lastBeat = 0, lastShape = -1e9, rttAvg = 0;
    function resize() {
      var dpr = Math.min(w.devicePixelRatio || 1, 2);
      var r = canvas.getBoundingClientRect();
      W = r.width; H = r.height;
      canvas.width = Math.max(1, W * dpr); canvas.height = Math.max(1, H * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    function kernel(dt) {
      if (dt < 0 || dt > 170) return 0;
      if (dt < 50) return Math.sin(dt / 50 * Math.PI);
      return -0.3 * Math.sin((dt - 50) / 120 * Math.PI);
    }
    this.feed = function (espNow, list) {
      var recv = performance.now();
      var o = recv - espNow;
      offset = offset == null ? o : (o < offset ? o : offset * 0.95 + o * 0.05);
      list.forEach(function (b) {
        var t = b[0] + offset;
        lastBeat = Math.max(lastBeat, t);
        rttAvg = rttAvg ? rttAvg * 0.8 + b[1] * 0.2 : b[1];
        if (t - lastShape >= 200) { shapes.push({ t: t, rtt: b[1] }); lastShape = t; }
      });
    };
    this.reset = function () { shapes = []; lastBeat = 0; };
    function frame() {
      var now = performance.now();
      var silent = !lastBeat || now - lastBeat > SILENT_MS;
      if (silent && shapes.length) shapes = [];
      while (shapes.length && now - shapes[0].t > WINDOW + 400) shapes.shift();
      var health = silent ? 'silent' : (rttAvg > 150 ? 'slow' : 'alive');
      if (host.dataset.health !== health) host.dataset.health = health;
      ctx.clearRect(0, 0, W, H);
      var mid = H * 0.62;
      var grad = ctx.createLinearGradient(0, 0, W, 0);
      var col = silent ? '142,155,174' : (rttAvg > 150 ? '139,92,255' : '0,229,255');
      grad.addColorStop(0, 'rgba(' + col + ',0)');
      grad.addColorStop(0.35, 'rgba(' + col + ',.75)');
      grad.addColorStop(1, 'rgba(' + col + ',1)');
      ctx.lineWidth = 2; ctx.lineJoin = 'round'; ctx.strokeStyle = grad;
      if (!silent) { ctx.shadowColor = 'rgba(' + col + ',.7)'; ctx.shadowBlur = 6; } else ctx.shadowBlur = 0;
      ctx.beginPath();
      for (var x = 0; x <= W; x += 1.5) {
        var tt = now - (W - x) / W * WINDOW;
        var y = mid;
        for (var i = 0; i < shapes.length; i++) {
          var s = shapes[i];
          var dt = tt - s.t;
          if (dt < 0 || dt > 170) continue;
          var amp = H * 0.5 * Math.max(0.3, Math.min(1, 1.15 - s.rtt / 200));
          y -= amp * kernel(dt);
        }
        if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.stroke();
      w.requestAnimationFrame(frame);
    }
    resize();
    w.addEventListener('resize', resize);
    w.requestAnimationFrame(frame);
  }
  G.heartbeat = null;
  G.attachHeartbeat = function (canvas, host) { G.heartbeat = new Heartbeat(canvas, host || canvas.parentNode); return G.heartbeat; };

  /* -------------------------------------------------------- native events */
  G.nativeEvent = function (type, payload) {
    var p = payload;
    if (typeof payload === 'string') { try { p = JSON.parse(payload); } catch (e) { p = payload; } }
    G.emit('native:' + type, p);
  };

  /* ------------------------------------------------------------------ boot */
  G.init = function () {
    if (G.ready) return G.root;
    G.ready = true;
    G.root = oneFace();
    buildCues();
    buildAssistant();
    tickClock();
    setInterval(tickClock, 30000);
    phoneBatteryFallback();
    var mo = new MutationObserver(function () {
      if (d.querySelectorAll('#motorboy').length > 1) oneFace();
      queueGuard();
    });
    mo.observe(d.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['disabled', 'class', 'hidden', 'open'] });
    w.addEventListener('scroll', queueGuard, { passive: true });
    w.addEventListener('resize', queueGuard);
    d.addEventListener('toggle', queueGuard, true);
    setInterval(queueGuard, 900);
    queueGuard();
    return G.root;
  };
})(window, document);
