// Stand-in for the ESP8266 REST API (shapes copied from main.cpp).
//   PORT=8765   listen port (default 8765)
//   BAT=13.9    battery volts reported while connected
//   MODE        flat  (default): constant TPS and O2, steady RPM -> O2/TPS checks should warn
//               swing: every channel varies -> all checks should be OK
//               stuck: RPM swings, TPS frozen -> TPS check should warn
//   ERRPCT=0    percent of live requests answered with a K-Line error (for the link check)
const http = require('http');
const fs = require('fs');
const path = require('path');
const TOKEN = 'tok';
const html = fs.readFileSync(path.join(__dirname, '../../ecu_src/ESP8266_Firmware/ui_v2/index.html'));
const MODE = process.env.MODE || 'flat';
const BAT = Number(process.env.BAT || 13.9);
const ERRPCT = Number(process.env.ERRPCT || 0);
let connected = false, liveOn = false, t = 0;
let okCount = 10, errCount = 0;

function liveValues() {
  const x = Date.now() / 1000;
  // battery always reported (as the original mock did); other channels only when connected
  if (!connected) return { rpm: 0, tps: 0, bat: BAT, ect: 0, o2: 0, ign: 0, inj: 0 };
  if (MODE === 'swing') return {
    rpm: Math.round(1500 + 1200 * Math.sin(x)), tps: Math.round(20 + 15 * Math.sin(x * 1.3)),
    bat: BAT, ect: 88, o2: +(0.45 + 0.4 * Math.sin(x * 2)).toFixed(2), ign: 14.5, inj: 2.31,
  };
  if (MODE === 'stuck') return {
    rpm: Math.round(1500 + 1200 * Math.sin(x)), tps: 22, bat: BAT, ect: 88,
    o2: +(0.45 + 0.4 * Math.sin(x * 2)).toFixed(2), ign: 14.5, inj: 2.31,
  };
  return { rpm: 2450, tps: 22, bat: BAT, ect: 88, o2: 0.45, ign: 14.5, inj: 2.31 };
}

const send = (res, code, obj) => { res.writeHead(code, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(obj)); };

http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x');
  const auth = req.headers['x-motorboy-app'] === TOKEN;  // header only, same as firmware
  if (u.pathname === '/' || u.pathname === '/index.html') {
    if (!auth) { res.writeHead(403); return res.end('403 Forbidden'); }
    res.writeHead(200, { 'Content-Type': 'text/html' }); return res.end(html);
  }
  if (!auth) { res.writeHead(403, { 'Content-Type': 'text/plain' }); return res.end('403 Forbidden'); }
  t++;
  if (u.pathname === '/api/status') return send(res, 200, {
    link: { ecu: connected, rtt: 40, age: 100, ok: okCount, err: errCount, live: liveOn, id: connected ? '8E1A002C' : '' },
    job: { kind: 'none', state: 'idle', stage: '', pct: 0, done: 0, total: 0, msg: '' },
    // Box mode as the firmware reports it when idle (see include/box_mode.h). Without this list the UI locks every command.
    mode: 'idle',
    allowed: ['status','map_get','connect','live','dtc_read','dtc_clear','checksum','checksum_fix','upload','map_set','dump_start','flash_start','dismiss','download','ota'],
    files: { upload: 0, dump: 0, backup: 0, free: 1000000 },
  });
  if (u.pathname === '/api/live') {
    if (connected && liveOn) {
      if (Math.random() * 100 < ERRPCT) { errCount++; return send(res, 503, { ok: false, error: 'K-Line timeout' }); }
      okCount++;
    }
    return send(res, 200, { now: 1, seq: t, ecu: connected && liveOn, ...liveValues() });
  }
  if (u.pathname === '/api/upload' && req.method === 'POST') {
    let n = 0; req.on('data', c => { n += c.length; });
    return req.on('end', () => send(res, 200, { ok: true, size: 32768, sizeKB: 32 }));
  }
  if (u.pathname === '/api/checksum') return send(res, 200, { ok: true, size: 32768, sizeKB: 32, sizeOk: true, valid: true, valid16: true, valid32: false, algo: 'SUM16' });
  if (u.pathname === '/api/connect') { connected = true; return send(res, 200, { ok: true }); }
  if (u.pathname === '/api/livemode') { liveOn = u.searchParams.get('on') === '1'; return send(res, 200, { ok: true }); }
  if (u.pathname === '/api/dtc') return send(res, 200, { ok: true, codes: [] });
  return send(res, 404, { ok: false, error: 'not found' });
}).listen(Number(process.env.PORT || 8765), '127.0.0.1', () => console.log('mock on ' + (process.env.PORT || 8765) + ' mode=' + MODE));
