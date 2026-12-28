const PAGE_PATH = require('path').join(__dirname, '../../ecu_src/ESP8266_Firmware/ui_v2/index.html');
const { JSDOM } = require('jsdom');
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
let fails = 0;
const check = (n, c) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + n); };
function open(url, tok) {
  return new JSDOM(require('fs').readFileSync(PAGE_PATH, 'utf8'), {
    runScripts: 'dangerously', url, pretendToBeVisual: true,
    beforeParse(w) {
      if (tok) w.sessionStorage.setItem('mb.token', tok);
      w.confirm = () => true; w.scrollTo = () => {};
      w.fetch = (p, o) => fetch('http://127.0.0.1:8765' + p, o);
    },
  });
}
(async () => {
  // 1) correct token over http -> live mode, no demo
  const dom = open('http://127.0.0.1:8765/', 'tok');
  const d = dom.window.document, q = (id) => d.getElementById(id);
  await sleep(1500);
  check('http mode shows OFFLINE before connect', q('pill-txt').textContent.includes('OFFLINE'));
  check('no demo on http', !q('pill-txt').textContent.startsWith('DEMO'));
  check('no token in URL', dom.window.location.search === '');
  q('pill').click();
  await sleep(2000);
  check('ECU ONLINE after connect', q('pill-txt').textContent.includes('ONLINE'));
  check('rpm from firmware value 2,450', q('rpm').textContent === '2,450');
  check('ign 14.5', q('ign').textContent === '14.5');
  check('battery 13.9', q('bat').textContent.startsWith('13.9'));
  check('o2 0.45', q('o2').textContent.startsWith('0.45'));
  check('auth header accepted (live data flows)', q('tps').textContent.startsWith('22'));
  check('battery SAFE on http', (d.getElementById('safe-txt').textContent) === 'SAFE');
  dom.window.close();

  // 2) wrong token -> token error, no demo fallback
  const bad = open('http://127.0.0.1:8765/', 'wrong');
  await sleep(2500);
  const bd = bad.window.document;
  check('wrong token -> TOKEN message', bd.getElementById('pill-txt').textContent.includes('TOKEN'));
  check('wrong token -> not demo', !bd.getElementById('pill-txt').textContent.startsWith('DEMO'));
  bad.window.close();

  // 3) network down -> shows an honest NO LINK state after 3 failures (never fake data)
  const dead = new JSDOM(require('fs').readFileSync(PAGE_PATH, 'utf8'), {
    runScripts: 'dangerously', url: 'http://127.0.0.1:9/', pretendToBeVisual: true,
    beforeParse(w) { w.sessionStorage.setItem('mb.token', 'tok'); w.scrollTo = () => {}; w.fetch = (p, o) => fetch('http://127.0.0.1:9' + p, o); },
  });
  await sleep(4500);
  const deadTxt = dead.window.document.getElementById('pill-txt').textContent;
  check('link down x3 -> NO LINK message', deadTxt.includes('ไม่ตอบสนอง'));
  check('link down x3 -> not DEMO', !deadTxt.startsWith('DEMO'));
  dead.window.close();

  console.log(fails ? 'RESULT FAILURES=' + fails : 'RESULT ALL PASS');
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error('CRASH', e); process.exit(2); });
