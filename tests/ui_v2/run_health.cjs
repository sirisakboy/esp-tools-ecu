// Health-scan verdicts against the mock in several modes. Each case starts its own mock.
//   node run_health.cjs
const { JSDOM } = require('jsdom');
const { spawn } = require('child_process');
const path = require('path');
const PAGE_PATH = path.join(__dirname, '../../ecu_src/ESP8266_Firmware/ui_v2/index.html');
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
let fails = 0;
const check = (n, c) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + n); };

function startMock(port, env) {
  const p = spawn(process.execPath, [path.join(__dirname, 'mock_env.cjs')], { env: { ...process.env, PORT: String(port), ...env }, stdio: 'ignore' });
  return p;
}

async function scanCase(label, env, expect) {
  const port = 8790 + Math.floor(Math.random() * 500);
  const mock = startMock(port, env);
  await sleep(600);
  const base = 'http://127.0.0.1:' + port;
  const dom = new JSDOM(require('fs').readFileSync(PAGE_PATH, 'utf8'), {
    runScripts: 'dangerously', pretendToBeVisual: true, url: base + '/',
    beforeParse(w) {
      w.sessionStorage.setItem('mb.token', 'tok');
      w.confirm = () => true; w.scrollTo = () => {};
      // a poll timer can fire after close(); keep that from killing the runner
      w.addEventListener('error', (e) => { e.preventDefault(); });
      w.fetch = (p, o) => fetch(new URL(p, base).href, o);
    },
  });
  const w = dom.window, d = w.document, q = (id) => d.getElementById(id);
  try {
    await sleep(1200);
    q('pill').click();
    // with ERRPCT the first live polls can fail; wait for one good sample before scanning
    for (let i = 0; i < 40 && !w.eval('!!S.live'); i++) await sleep(250);
    await sleep(300);
    d.querySelector('.tab[data-v="health"]').click();
    await sleep(100);
    q('btn-scan').click();
    const t0 = Date.now();
    while (Date.now() - t0 < 16000 && !q('scan-txt').textContent.startsWith('เสร็จ')) await sleep(200);
    const done = q('scan-txt').textContent.startsWith('เสร็จ');
    check(label + ': scan finished', done);
    const cards = [...q('health-list').querySelectorAll('.hcard')];
    const byName = (frag) => cards.find(c => c.querySelector('.nm').textContent.includes(frag));
    const st = (frag) => { const c = byName(frag); return c ? c.querySelector('.badge').textContent : 'MISSING'; };
    for (const [frag, want] of expect) {
      check(label + ': ' + frag + ' -> ' + want + ' (got ' + st(frag) + ')', st(frag) === want);
    }
    return cards;
  } finally {
    w.close();
    mock.kill();
  }
}

(async () => {
  // 1) healthy: every channel varies and the link is clean
  await scanCase('swing', { MODE: 'swing' }, [
    ['สัญญาณ RPM', 'OK'], ['ลิ้นเร่ง', 'OK'], ['O2', 'OK'], ['อุณหภูมิ', 'OK'],
    ['ระบบชาร์จ', 'OK'], ['การเชื่อมต่อ', 'OK'], ['IAT', 'NO DATA'], ['MAP', 'NO DATA'],
  ]);

  // 2) O2 frozen while warm and running -> DEGRADED; TPS cannot be checked (RPM steady)
  await scanCase('flat', { MODE: 'flat' }, [
    ['O2', 'DEGRADED'], ['ลิ้นเร่ง', 'NO DATA'], ['ระบบชาร์จ', 'OK'],
  ]);

  // 3) TPS frozen while RPM sweeps -> DEGRADED (spec rule: stuck only when RPM moves >= 800)
  await scanCase('stuck', { MODE: 'stuck' }, [
    ['ลิ้นเร่ง', 'DEGRADED'], ['O2', 'OK'],
  ]);

  // 4) battery below 13 V while running -> charging low
  await scanCase('lowcharge', { MODE: 'swing', BAT: '12.4' }, [
    ['ระบบชาร์จ', 'DEGRADED'],
  ]);

  // 5) about half the K-Line requests fail -> link FAULT
  await scanCase('linkerr', { MODE: 'swing', ERRPCT: '50' }, [
    ['การเชื่อมต่อ', 'FAULT'],
  ]);

  console.log(fails ? 'RESULT FAILURES=' + fails : 'RESULT ALL PASS');
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error('CRASH', e); process.exit(2); });
