const PAGE_PATH = require('path').join(__dirname, '../../ecu_src/ESP8266_Firmware/ui_v2/index.html');
const { JSDOM } = require('jsdom');
const fs = require('fs');
const html = fs.readFileSync(PAGE_PATH, 'utf8');
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
let fails = 0;
(async () => {
  const dom = new JSDOM(html, {
    runScripts: 'dangerously', url: 'file:///tmp/ui.html', pretendToBeVisual: true,
    beforeParse(w) {
      w.confirm = () => true; w.alert = () => {}; w.scrollTo = () => {};
      w.URL.createObjectURL = () => 'blob:x'; w.URL.revokeObjectURL = () => {};
      w.HTMLAnchorElement.prototype.click = () => {};
    },
  });
  const w = dom.window, d = w.document;
  const errs = [];
  w.addEventListener('error', e => errs.push(e.message));
  const q = (id) => d.getElementById(id);
  const check = (name, cond) => { if (!cond) fails++; console.log((cond ? 'PASS ' : 'FAIL ') + name); };

  await sleep(1500);
  check('demo mode on file://', q('pill-txt').textContent.startsWith('DEMO'));
  check('rpm placeholder before connect', q('rpm').textContent === '----');
  check('NO SIGNAL shown before connect', q('nosig').classList.contains('show'));
  q('pill').click();
  await sleep(2000);
  check('after connect rpm numeric', /^\d[\d,]*$/.test(q('rpm').textContent));
  check('tps filled', !q('tps').textContent.startsWith('--'));
  check('speed/gear N/A', q('spd').textContent === 'N/A' && q('gear').textContent === 'N/A');
  check('IAT N/A', q('iat').textContent === 'N/A');
  check('NO SIGNAL hidden after connect', !q('nosig').classList.contains('show'));

  d.querySelector('.tab[data-v="dtc"]').click(); await sleep(50);
  check('DTC not CLEAN before read', !q('dtc-list').textContent.includes('NO FAULTS'));
  q('btn-read').click(); await sleep(500);
  check('DTC count 1', q('dtc-count').textContent === '1');
  check('CURRENT + STORED cards', q('dtc-list').textContent.includes('CURRENT') && q('dtc-list').textContent.includes('STORED'));

  d.querySelector('.tab[data-v="flash"]').click(); await sleep(1200);
  check('battery SAFE', q('safe-txt').textContent === 'SAFE');
  check('write locked before file', q('btn-write').disabled === true);
  const input = q('file');
  const setFile = (f) => {
    Object.defineProperty(input, 'files', { value: [f], configurable: true });
    input.dispatchEvent(new w.Event('change'));
  };
  setFile(new w.File([Buffer.alloc(32 * 1024, 0x11)], 'test.bin'));
  await sleep(900);
  check('file name shown', q('file-name').textContent === 'test.bin');
  check('size supported chip', q('file-badges').textContent.includes('SIZE SUPPORTED'));
  check('checksum chip', q('file-badges').textContent.includes('CHECKSUM OK'));
  check('write locked even when ready (WRITE_LOCKED)', q('btn-write').disabled === true);
  check('ECU id shown', q('ecu-id').textContent.includes('8E'));

  setFile(new w.File([Buffer.alloc(40 * 1024)], 'bad.bin'));
  await sleep(600);
  check('40KB rejected by size', q('file-badges').textContent.includes('NOT SUPPORTED'));
  check('write disabled for bad size', q('btn-write').disabled === true);

  setFile(new w.File(['hello'], 'x.txt'));
  await sleep(300);
  check('non-.bin rejected in log', q('term').textContent.includes('ไฟล์ต้องเป็น .bin'));

  setFile(new w.File([Buffer.alloc(32 * 1024, 0x11)], 'test.bin'));
  await sleep(900);
  // progress/abort are checked on the READ job (WRITE is locked)
  q('btn-read-ecu').click();
  await sleep(1200);
  check('demo job progressing', Number(q('pct').textContent.replace('%', '')) > 0);
  check('abort visible while running', !q('btn-abort').classList.contains('hide'));
  await sleep(6000);
  check('demo job done', q('stage').textContent.includes('SIMULATION'));

  check('no page errors', errs.length === 0);
  if (errs.length) console.log(errs);
  console.log('--- term tail ---\n' + q('term').textContent.split('\n').slice(-6).join('\n'));
  w.close();
  console.log(fails ? 'RESULT FAILURES=' + fails : 'RESULT ALL PASS');
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error('CRASH', e); process.exit(2); });
