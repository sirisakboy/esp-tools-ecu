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
    runScripts: 'dangerously', url: 'http://127.0.0.1:9/', pretendToBeVisual: true,
    beforeParse(w) {
      w.scrollTo = () => {}; w.confirm = () => true;
      w.fetch = () => new Promise(() => {});           // link never answers; we only test the native path
      w.MotorBoyNative = {
        token: () => 'tok', vibrate: () => {}, download: () => {},
        otaInfo: () => JSON.stringify(info),
        otaCheck: () => calls.push('check'), otaPush: () => calls.push('push'), otaCheckVersion: (v) => calls.push('check:' + v),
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
  // ---- version picker: upgrade/downgrade list from the cached manifest
  info = { enabled: true, version: 'demo-0.1.7', latest: 'demo-0.2.0', updateAvailable: true,
           versions: ['demo-0.2.0', 'demo-0.1.9', 'demo-0.1.8', 'demo-0.1.7', 'demo-0.1.6'], fwReady: false, fsReady: false };
  hook('ota', JSON.stringify({ phase: 'done', msg: 'x' }));
  await sleep(50);
  const opts = [...q('ota-ver').options].map(o => o.value);
  check('version list shows the 5 kept releases', opts.length === 5 && opts[4] === 'demo-0.1.6');
  check('installed version is selected', q('ota-ver').value === 'demo-0.1.7');
  check('update notice names the newest version', q('ota-note').textContent.includes('มีเวอร์ชันใหม่: demo-0.2.0'));
  q('ota-ver').value = 'demo-0.1.6'; q('ota-ver').dispatchEvent(new w.Event('change'));
  check('older pick shows the downgrade warning', q('ota-warn').textContent.includes('ย้อนกลับ'));
  check('get button enabled for the pick', q('btn-ota-get').disabled === false);
  q('btn-ota-get').click();
  check('get calls otaCheckVersion with the pick', calls.includes('check:demo-0.1.6'));
  q('ota-ver').value = 'demo-0.2.0'; q('ota-ver').dispatchEvent(new w.Event('change'));
  check('newer pick has no downgrade warning', q('ota-warn').textContent === '');
  w.close();
  console.log(fails ? 'RESULT FAILURES=' + fails : 'RESULT ALL PASS');
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error('CRASH', e); process.exit(2); });
