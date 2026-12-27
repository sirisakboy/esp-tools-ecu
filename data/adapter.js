/* ==========================================================================
   MOTORBOY CENTRAL V4.1 — L2 ADAPTER (NAMESPACE, CONFLICT GUARD, UNIVERSAL GUARD)
   ========================================================================== */
window.MOTORBOY = window.MOTORBOY || {};
window.MOTORBOY.PROJECT = window.MOTORBOY.PROJECT || {};

(function () {
  // 1. Namespace Isolation
  const NS = window.MOTORBOY.PROJECT.GARAGE = {
    projectId: 'GARAGE_ECU_PRO',
    version: '4.1',
    faceId: 'MB-33-MASTER-001',
    quietMode: false,
    lastAvoidTime: 0,
    hideTimer: null
  };

  // 2. Conflict Guard & One Face Rule (#motorboy single instance check)
  function initConflictGuard() {
    if (document.querySelector('#motorboy')) {
      return; // Already initialized, prevent duplicate instance
    }
    const marker = document.createElement('div');
    marker.id = 'motorboy';
    marker.dataset.faceId = NS.faceId;
    marker.dataset.project = NS.projectId;
    marker.style.display = 'none';
    document.body.appendChild(marker);
  }

  // 3. Universal Guard: One-Line AI Ending Banner (Auto Hide 3000ms + Quiet Mode)
  NS.showEnding = function (endingType, oneLineTH, riskNote) {
    if (NS.quietMode) return;
    const banner = document.getElementById('mbEndingBanner');
    const textEl = document.getElementById('mbEndingText');
    const badgeEl = document.getElementById('mbEndingBadge');
    if (!banner || !textEl || !badgeEl) return;

    const tagMap = {
      BULL_UP: 'PASS',
      BEAR_DOWN: 'ALERT',
      SIDEWAY_WAIT: 'WAIT',
      BREAKOUT_START: 'ACTIVE'
    };
    badgeEl.innerText = tagMap[endingType] || 'INFO';
    textEl.innerText = riskNote ? `${oneLineTH} (${riskNote})` : oneLineTH;

    banner.classList.add('show');
    clearTimeout(NS.hideTimer);
    NS.hideTimer = setTimeout(() => {
      banner.classList.remove('show');
    }, 3000); // Guard #5: hideAfter(3000)
  };

  // 4. Universal Guard: Smart Avoidance (100px proximity to NEVER_BLOCK buttons, max 1 move per 5s)
  function initUniversalGuard() {
    const bubble = document.getElementById('mbGuardBubble');
    if (!bubble) return;

    bubble.addEventListener('click', () => {
      NS.quietMode = !NS.quietMode;
      bubble.innerText = NS.quietMode ? 'MUTE' : 'MB';
      bubble.classList.toggle('ghost', NS.quietMode);
      NS.log(NS.quietMode ? '[GUARD] เปิดโหมดทำงานเงียบ (Quiet Mode)' : '[GUARD] เปิดการแจ้งเตือนปกติ');
    });

    document.addEventListener('mousemove', (e) => {
      const now = Date.now();
      if (now - NS.lastAvoidTime < 5000) return; // Max 1 avoidance per 5 seconds

      const criticalBtns = document.querySelectorAll('[data-never-block="true"]');
      for (const btn of criticalBtns) {
        const rect = btn.getBoundingClientRect();
        const nearX = e.clientX >= rect.left - 100 && e.clientX <= rect.right + 100;
        const nearY = e.clientY >= rect.top - 100 && e.clientY <= rect.bottom + 100;
        if (nearX && nearY) {
          bubble.classList.toggle('avoid-left');
          NS.lastAvoidTime = now;
          break;
        }
      }
    });
  }

  // 5. WebSocket Transport Bridge
  NS.initWS = function () {
    const ws = new WebSocket(`ws://${location.hostname}/ws`);
    NS.ws = ws;

    ws.onopen = () => {
      const dot = document.getElementById('wsDot');
      const txt = document.getElementById('wsText');
      if (dot) dot.classList.add('online');
      if (txt) txt.innerText = 'ONLINE';
      NS.log('[ADAPTER] เชื่อมต่อ MotorBoy Central V4.1 สำเร็จ');
    };

    ws.onclose = () => {
      const dot = document.getElementById('wsDot');
      const txt = document.getElementById('wsText');
      if (dot) dot.classList.remove('online');
      if (txt) txt.innerText = 'OFFLINE';
      setTimeout(NS.initWS, 2000);
    };

    ws.onmessage = (e) => {
      try {
        const d = JSON.parse(e.data);
        if (d.type === 'ending') {
          NS.showEnding(d.endingType, d.oneLineTH, d.riskNote);
        }
        if (typeof window.onECUData === 'function') {
          window.onECUData(d);
        }
        if (d.log) NS.log(d.log);
      } catch (err) {
        NS.log(e.data);
      }
    };
  };

  NS.sendCmd = function (cmd) {
    if (NS.ws && NS.ws.readyState === WebSocket.OPEN) {
      NS.ws.send(cmd);
      NS.log('[CMD] ' + cmd);
    } else {
      NS.showEnding('BEAR_DOWN', 'ยังไม่เชื่อมต่อ Wi-Fi ของอุปกรณ์ ESP8266');
    }
  };

  NS.log = function (msg) {
    const box = document.getElementById('logBox');
    if (box) {
      box.innerHTML += `<div>${msg}</div>`;
      box.scrollTop = box.scrollHeight;
    }
  };

  window.addEventListener('DOMContentLoaded', () => {
    initConflictGuard();
    initUniversalGuard();
    NS.initWS();
  });
})();
