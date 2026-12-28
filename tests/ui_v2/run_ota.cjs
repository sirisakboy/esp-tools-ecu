// OTA card and the native event hook, against a stubbed window.MotorBoyNative (as the APK provides).
//   node run_ota.cjs
const { JSDOM } = require('jsdom');
const path = require('path');
const PAGE_PATH = path.join(__dirname, '../../ecu_src/ESP8266_Firmware/ui_v2/index.html');
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
let fails = 0;
const check = (n, c) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + n); };
(async () => {
  const calls = [];
  let info = { enabled: true, version: '4.2.0', fwReady: true, fsReady: false };
  const dom = new JSDOM(require('fs').readFileSync(PAGE_PATH, 'utf8'), {
    runScripts: 'dangerously', url: 'http://127.0.0.1:9/?token=tok', pretendToBeVisual: true,
    beforeParse(w) {
      w.scrollTo = () => {}; w.confirm = () => true;
      w.fetch = () => new Promise(() => {});           // link never answers; we only test the native path
      w.MotorBoyNative = {
        token: () => 'tok', vibrate: () => {}, download: () => {},
        otaInfo: () => JSON.stringify(info),
        otaCheck: () => calls.push('check'), otaPush: () => calls.push('push'),
      };
    },
  });
  const w = dom.window, d = w.document, q = (id) => d.getElementById(id);
  await sleep(400);
  check('OTA card visible in the native app', !q('ota-card').classList.contains('hide'));
  check('OTA note shows the loaded version', q('ota-note').textContent.includes('4.2.0'));
  check('push enabled when firmware is ready', q('btn-ota-push').disabled === false);
  check('check enabled when a URL is set', q('btn-ota-check').disabled === false);
  q('btn-ota-check').click(); check('check calls MotorBoyNative.otaCheck', calls[0] === 'check');
  q('btn-ota-push').click();  check('push calls MotorBoyNative.otaPush', calls[1] === 'push');
  // the APK delivers progress as a JSON string through the GARAGE hook
  const hook = w.MOTORBOY.PROJECT.GARAGE.nativeEvent;
  check('nativeEvent hook exists', typeof hook === 'function');
  hook('ota', JSON.stringify({ phase: 'fw', pct: 40, msg: 'กำลังส่ง firmware' }));
  await sleep(50);
  check('progress event updates the note', q('ota-prog').textContent.includes('40%'));
  hook('ota', JSON.stringify({ phase: 'error', msg: 'hash ไม่ตรง' }));
  await sleep(50);
  check('error event shows the message', q('ota-prog').textContent.includes('hash ไม่ตรง'));
  check('error event clears the running flag', q('btn-ota-check').disabled === false);
  hook('ota', JSON.stringify({ phase: 'done', msg: 'อัปเดตเสร็จ' }));
  await sleep(50);
  check('done event shows completion', q('ota-prog').textContent.includes('อัปเดตเสร็จ'));
  w.close();
  console.log(fails ? 'RESULT FAILURES=' + fails : 'RESULT ALL PASS');
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error('CRASH', e); process.exit(2); });
