const PAGE_PATH = require('path').join(__dirname, '../../ecu_src/ESP8266_Firmware/ui_v2/index.html');
const { JSDOM } = require('jsdom');
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
(async () => {
  const dom = new JSDOM(require('fs').readFileSync(PAGE_PATH, 'utf8'), {
    runScripts: 'dangerously', url: 'http://127.0.0.1:8766/', pretendToBeVisual: true,
    beforeParse(w) { w.sessionStorage.setItem('mb.token', 'tok'); w.confirm = () => true; w.scrollTo = () => {}; w.fetch = async (p, o = {}) => {
        if (o.body && o.body.entries) {  // jsdom FormData -> Node FormData
          const fd = new FormData();
          for (const [k, v] of o.body.entries()) {
            const buf = await new Promise((res) => { const r = new w.FileReader(); r.onload = () => res(Buffer.from(r.result)); r.readAsArrayBuffer(v); });
            fd.append(k, new Blob([buf]), v.name); }
          o = { ...o, body: fd };
        }
        return fetch('http://127.0.0.1:8766' + p, o);
      }; } });
  const w = dom.window, d = w.document;
  await sleep(1200); d.getElementById('pill').click(); await sleep(1800);
  const input = d.getElementById('file');
  Object.defineProperty(input, 'files', { value: [new w.File([Buffer.alloc(32*1024,0x11)], 'a.bin')], configurable: true });
  input.dispatchEvent(new w.Event('change')); await sleep(1000);
  const ok = [
    ['battery 11.9 -> LOW BATT LOCK', d.getElementById('safe-txt').textContent === 'LOW BATT LOCK'],
    ['write disabled at 11.9 V even with valid file', d.getElementById('btn-write').disabled === true],
    ['file itself still reported valid', d.getElementById('file-badges').textContent.includes('CHECKSUM OK')],
  ];
  ok.forEach(([n, c]) => console.log((c ? 'PASS ' : 'FAIL ') + n));
  const fails = ok.filter(x => !x[1]).length;
  w.close(); console.log(fails ? 'RESULT FAILURES=' + fails : 'RESULT ALL PASS'); process.exit(fails ? 1 : 0);
})().catch(e => { console.error('CRASH', e); process.exit(2); });
