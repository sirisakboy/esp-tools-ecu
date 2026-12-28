// ECU profile card (Android app) against a stubbed window.MotorBoyNative.
//   NODE_PATH=/tmp/uitest/node_modules node run_profile.cjs
const { JSDOM } = require('jsdom');
const path = require('path');
const PAGE_PATH = path.join(__dirname, '../../ecu_src/ESP8266_Firmware/ui_v2/index.html');
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
let fails = 0;
const check = (n, c) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + n); };

(async () => {
  const calls = [];
  let dumpState = 'read0';
  const match = { confidence: 'size', profile: { model: 'Civic', year: '2001', ecuCode: 'ABC123', checksumOffset: null, seen: 2 } };
  const html = require('fs').readFileSync(PAGE_PATH, 'utf8');

  // ---- native app: card visible, learn/match/export wired
  const dom = new JSDOM(html, {
    runScripts: 'dangerously', url: 'http://127.0.0.1:9/', pretendToBeVisual: true,
    beforeParse(w) {
      w.scrollTo = () => {}; w.confirm = () => true;
      w.fetch = () => new Promise(() => {});
      w.MotorBoyNative = {
        token: () => 'tok', vibrate: () => {}, download: () => {},
        otaInfo: () => JSON.stringify({ enabled: false }), otaCheck: () => {}, otaPush: () => {},
        profileLearn: (...a) => { calls.push(['learn', ...a]); return JSON.stringify({ seen: 3, ecmId: a[0] }); },
        profileMatch: (...a) => { calls.push(['match', ...a]); return JSON.stringify(match); },
        profileExport: () => { calls.push(['export']); return 'Download/MotorBoy/ecu_profiles_learned_x.json'; },
        dumpNext: (id) => { calls.push(['next', id]); return dumpState; },
        dumpName: (id, code, off) => { calls.push(['name', id, code, off]); return 'read' + (dumpState === 'read0' ? '0' : '1') + '_NOECU_' + id + '_NOCS.bin'; },
        dumpReset: (id) => { calls.push(['reset', id]); dumpState = 'read0'; },
        download: (p, n) => { calls.push(['download', p, n]); },
      };
    },
  });
  const w = dom.window, d = w.document, q = (id) => d.getElementById(id);
  await sleep(400);
  check('profile card visible in the native app', !q('prof-card').classList.contains('hide'));

  w.profileRender({ link: { ecu: true, id: 'AABBCC' }, files: { dump: 131072 } });
  check('ECM ID shown spaced', q('prof-ecm').textContent === 'AA BB CC');
  check('size shown in KB', q('prof-size').textContent === '128 KB');
  check('new ECM ID is learned automatically', calls[0] && calls[0][0] === 'learn' && calls[0][1] === 'AABBCC' && calls[0][2] === '131072');
  check('match text shows the car name', q('prof-match').textContent.includes('รุ่น: Civic'));
  check('size match is reported as strongest', q('prof-match').textContent.includes('ตรงทั้ง ECM และขนาดไฟล์'));
  check('unknown checksum offset is shown as unknown', q('prof-match').textContent.includes('Checksum offset: ยังไม่ทราบ'));
  const learns = () => calls.filter(c => c[0] === 'learn').length;
  const n = learns();
  w.profileRender({ link: { ecu: true, id: 'AABBCC' }, files: { dump: 131072 } });
  check('same ECM and size is not learned twice in a row', learns() === n);

  q('prof-model').value = 'Civic EX'; q('prof-year').value = '2001-2003'; q('prof-code').value = 'abc123';
  q('btn-prof-save').click();
  const last = calls[calls.length - 1];
  check('save sends the typed car name and code', last[0] === 'learn' && last[3] === 'Civic EX' && last[4] === '2001-2003' && last[5] === 'abc123');
  check('save shows the seen count', q('prof-msg').textContent.includes('เคยเชื่อมต่อ 3 ครั้ง'));

  check('next dump is shown as read0 (before repair)', q('prof-next').textContent.includes('read0'));
  await w.downloadFile('dump');
  const dl = calls.filter(c => c[0] === 'download').pop();
  check('dump is saved with the rule name read0_..._NOCS.bin', dl && dl[2] === 'read0_NOECU_AABBCC_NOCS.bin');
  check('name request carries ECM ID and checksum offset (empty when unknown)', calls.some(c => c[0] === 'name' && c[1] === 'AABBCC' && c[3] === ''));
  dumpState = 'read1';
  w.profileRender({ link: { ecu: true, id: 'AABBCC' }, files: { dump: 131072 } });
  check('after one read the next dump is read1 (after repair)', q('prof-next').textContent.includes('read1'));
  await w.downloadFile('dump');
  const dl2 = calls.filter(c => c[0] === 'download').pop();
  check('second dump is saved as read1', dl2[2].startsWith('read1_'));
  q('btn-prof-reset').click();
  check('reset sends the ECM ID to the bridge', calls.some(c => c[0] === 'reset' && c[1] === 'AABBCC'));
  check('reset message says the next file is read0', q('prof-msg').textContent.includes('read0'));

  q('btn-prof-export').click();
  check('export calls the bridge and shows the path', calls.some(c => c[0] === 'export') && q('prof-msg').textContent.includes('ส่งออกแล้ว'));

  w.profileRender({ link: { ecu: false }, files: {} });
  check('no ECM ID -> prompt to connect, save disabled', q('prof-match').textContent.includes('เชื่อมต่อ ECU') && q('btn-prof-save').disabled);
  w.close();

  // ---- browser / demo: no native bridge, card stays hidden, render is a no-op
  const dom2 = new JSDOM(html, { runScripts: 'dangerously', url: 'http://127.0.0.1:9/', pretendToBeVisual: true,
    beforeParse(w2) { w2.scrollTo = () => {}; w2.fetch = () => new Promise(() => {}); } });
  await sleep(300);
  const d2 = dom2.window.document;
  check('profile card hidden outside the app', d2.getElementById('prof-card').classList.contains('hide'));
  let threw = false;
  try { dom2.window.profileRender({ link: { ecu: true, id: 'AA' }, files: { dump: 1 } }); } catch (e) { threw = true; }
  check('render outside the app does not throw', !threw);
  dom2.window.close();

  console.log(fails ? 'RESULT FAILURES=' + fails : 'RESULT ALL PASS');
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error('CRASH', e); process.exit(2); });
