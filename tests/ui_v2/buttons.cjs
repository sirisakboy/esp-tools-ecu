// Click-through test for every control in ui_v2/index.html, served by
// `python3 -m http.server 8080` in ecu_src/ESP8266_Firmware/ui_v2.
// No firmware is running, so the page must fall back to DEMO after /api/status returns 404.
//   usage: BASE=http://127.0.0.1:8080/index.html?demo=1 node buttons.cjs
const { JSDOM } = require('jsdom');
// ?demo=1 selects the simulator explicitly (no fake data is used without it)
const BASE = process.env.BASE || 'http://127.0.0.1:8080/index.html?demo=1';
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
// poll until cond() is true or timeout; avoids fixed sleeps racing the 1 s status loop
const waitFor = async (cond, ms = 9000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { try { if (cond()) return true; } catch (e) {} await sleep(100); } return false; };
let fails = 0;
const check = (name, cond) => { if (!cond) fails++; console.log((cond ? 'PASS ' : 'FAIL ') + name); };

(async () => {
  const html = await (await fetch(BASE)).text();
  const dom = new JSDOM(html, {
    runScripts: 'dangerously', pretendToBeVisual: true, url: BASE,
    beforeParse(w) {
      w.confirm = () => true;          // every confirm() in the page is accepted
      w.scrollTo = () => {};
      w.URL.createObjectURL = () => 'blob:x';
      w.URL.revokeObjectURL = () => {};
      w.HTMLAnchorElement.prototype.click = function () { w.__downloads = (w.__downloads || []).concat(this.download); };
      w.fetch = (p, o = {}) => fetch(new URL(p, BASE).href, o);
    },
  });
  const w = dom.window;
  const errs = [];
  w.addEventListener('error', e => errs.push(e.message));
  await sleep(1800);
  const d = w.document, q = (id) => d.getElementById(id);
  const term = () => q('term').textContent;

  // ---- start state: no firmware -> demo
  check('404 from /api/status -> DEMO', q('pill-txt').textContent.startsWith('DEMO'));
  check('telemetry shows NO SIGNAL before connect', q('nosig').classList.contains('show'));

  // ---- status pill (connect)
  q('pill').click(); await sleep(1500);
  check('pill connects demo ECU', !q('nosig').classList.contains('show'));
  check('RPM is numeric after connect', /^\d[\d,]*$/.test(q('rpm').textContent));
  check('TPS/ECT/BAT filled', !q('tps').textContent.startsWith('--') && !q('ect').textContent.startsWith('--') && !q('bat').textContent.startsWith('--'));
  check('speed/gear/IAT/MAP are N/A', q('spd').textContent === 'N/A' && q('gear').textContent === 'N/A' && q('iat').textContent === 'N/A');

  // ---- tabs
  const tab = (v) => d.querySelector('.tab[data-v="' + v + '"]');
  const visible = (v) => !q('v-' + v).classList.contains('hide');
  tab('dtc').click(); await sleep(50);
  check('DTC tab shows DTC view only', visible('dtc') && !visible('tele') && !visible('flash'));
  check('DTC tab marked active', tab('dtc').classList.contains('act'));
  check('no CLEAN card before reading', !q('dtc-list').textContent.includes('NO FAULTS'));

  // ---- DTC buttons
  q('btn-read').click(); await sleep(600);
  check('READ CODES lists codes', q('dtc-count').textContent === '1');
  check('CURRENT and STORED badges', q('dtc-list').textContent.includes('CURRENT') && q('dtc-list').textContent.includes('STORED'));
  q('btn-clear').click(); await sleep(700);
  check('CLEAR DTC empties list (confirm accepted)', q('dtc-count').textContent === '0' && q('dtc-list').textContent.includes('NO FAULTS'));

  // ---- flasher
  tab('flash').click(); await sleep(1200);
  check('FLASHER view visible', visible('flash'));
  check('battery SAFE in demo', q('safe-txt').textContent === 'SAFE');
  check('WRITE disabled before a file is chosen', q('btn-write').disabled === true);
  check('READ/BACKUP enabled when connected and idle', q('btn-read-ecu').disabled === false);
  check('ABORT hidden when idle', q('btn-abort').classList.contains('hide'));

  const input = q('file');
  const pick = (file) => {
    Object.defineProperty(input, 'files', { value: [file], configurable: true });
    input.dispatchEvent(new w.Event('change'));
  };
  pick(new w.File([new Uint8Array(32 * 1024).fill(0x11)], 'stage1.bin'));
  await sleep(900);
  check('file picker shows name', q('file-name').textContent === 'stage1.bin');
  check('size + checksum badges', q('file-badges').textContent.includes('SIZE SUPPORTED') && q('file-badges').textContent.includes('CHECKSUM OK'));
  check('WRITE stays locked even with a valid file (WRITE_LOCKED)', q('btn-write').disabled === true);

  // ---- checksum panel: CHECK / algo buttons / FIX (demo: names containing 'broken' start invalid)
  pick(new w.File([new Uint8Array(32 * 1024).fill(0x22)], 'broken.bin')); await sleep(700);
  check('broken file -> checksum FAIL badge', q('ck-badge').textContent === 'FAIL');
  check('offset = size - 2 (0x007FFE for 32 KB SUM16)', q('ck-off').textContent === '0x007FFE');
  check('FIX enabled for a failing checksum', q('btn-fix').disabled === false);
  check('WRITE blocked while checksum fails', q('btn-write').disabled === true);
  q('ck-card').querySelector('.seg-b[data-algo="32"]').click(); await sleep(700);
  check('SUM32 selected -> offset 0x007FFC', q('ck-off').textContent === '0x007FFC');
  check('CHECK button names the algorithm', q('btn-ck').textContent === 'CHECK (SUM32)');
  q('ck-card').querySelector('.seg-b[data-algo="auto"]').click(); await sleep(700);
  q('btn-fix').click(); await sleep(700);
  check('FIX -> badge FIXED', q('ck-badge').textContent === 'FIXED');
  check('FIX disabled after fixing', q('btn-fix').disabled === true);
  check('WRITE still locked after FIX', q('btn-write').disabled === true);
  check('RECOVERY locked (writes ECU, same lock)', q('btn-recovery').disabled === true);
  check('SAVE UPLOADED FILE enabled once a file is loaded', q('btn-save-upload').disabled === false);
  pick(new w.File([new Uint8Array(32 * 1024).fill(0x11)], 'stage1.bin')); await sleep(800);

  pick(new w.File([new Uint8Array(40 * 1024)], 'bad.bin')); await sleep(600);
  check('40 KB rejected -> WRITE disabled', q('btn-write').disabled === true && q('file-badges').textContent.includes('NOT SUPPORTED'));
  pick(new w.File(['not a bin'], 'readme.txt')); await sleep(300);
  check('non-.bin rejected with log message', term().includes('ไฟล์ต้องเป็น .bin'));
  pick(new w.File([new Uint8Array(32 * 1024).fill(0x22)], 'stage1.bin')); await sleep(900);

  // ---- write is locked: clicking must not start a flash job (buttons are disabled, handler guards too)
  // A disabled button does not fire click in the DOM, so the test checks that no job was started.
  q('btn-write').click(); q('btn-recovery').click(); await sleep(400);
  check('locked WRITE/RECOVERY start no job', !term().includes('เริ่มเขียน ECU') && !term().includes('เริ่มกู้ชีพ'));

  // ---- read / backup (the job that drives progress and ABORT in demo)
  q('btn-read-ecu').click();
  check('READ locks the moment it is sent (no double tap)', q('btn-read-ecu').disabled === true && q('btn-read').disabled === true);
  await sleep(1100);
  check('READ/BACKUP starts a job', term().includes('เริ่มดูดไฟล์ ECU'));
  check('progress moves', await waitFor(() => Number(q('pct').textContent.replace('%', '')) > 0, 4000));
  check('ABORT visible while running', !q('btn-abort').classList.contains('hide'));
  check('SAVE LAST DUMP disabled while running', q('btn-save-dump').disabled === true);
  q('btn-abort').click();
  check('ABORT stops the job (log shows aborted)', await waitFor(() => term().includes('DUMP aborted')));

  // ---- read to completion, then save the dump from the box (no page-open trick needed)
  q('btn-read-ecu').click();
  check('READ/BACKUP runs to completion', await waitFor(() => term().includes('DUMP done')));
  check('SAVE LAST DUMP enabled after a finished read', await waitFor(() => q('btn-save-dump').disabled === false, 3000));
  q('btn-save-dump').click();
  check('SAVE LAST DUMP triggers download (demo: no file)', await waitFor(() => term().includes('DEMO: ไม่มีไฟล์จริงให้ดาวน์โหลด'), 2000));

  // ---- back to telemetry
  tab('tele').click(); await sleep(50);
  check('TELEMETRY tab restores view', visible('tele') && !visible('dtc'));

  // ---- HEALTH tab (demo simulator counts as connected, so the 10 s scan runs)
  tab('health').click(); await sleep(50);
  check('HEALTH tab shows health view only', visible('health') && !visible('tele') && !visible('dtc'));
  check('HEALTH tab marked active', tab('health').classList.contains('act'));
  check('scan button present', !!d.getElementById('btn-scan'));
  d.getElementById('btn-scan').click(); await sleep(400);
  check('scan starts and collects samples', /กำลังเก็บข้อมูล/.test(d.getElementById('scan-txt').textContent));
  check('scan button disabled while running', d.getElementById('btn-scan').disabled === true);
  const t0 = Date.now();
  while (Date.now() - t0 < 14000 && !/เสร็จ/.test(d.getElementById('scan-txt').textContent)) await sleep(250);
  check('scan finishes within 14 s', /เสร็จ/.test(d.getElementById('scan-txt').textContent));
  check('scan button re-enabled', d.getElementById('btn-scan').disabled === false);
  const cards = d.getElementById('health-list').querySelectorAll('.hcard');
  check('verdict cards rendered', cards.length >= 6);
  check('no card without a badge', [...cards].every(c => c.querySelector('.badge').textContent.length > 0));
  tab('tele').click(); await sleep(50);

  check('no uncaught page errors', errs.length === 0);
  if (errs.length) console.log(errs);
  w.close();
  console.log(fails ? 'RESULT FAILURES=' + fails : 'RESULT ALL PASS');
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error('CRASH', e); process.exit(2); });
