import { useMemo, useState } from "react";
import Preview from "./Preview";
import zipUrl from "./assets/MotorBoy_ECU_Ecosystem_V4.1.zip?url";
import builderSrc from "./assets/build_motorboy_ecu.py.txt?raw";

const TREE = `MotorBoy_ECU_Ecosystem_V4.1/
├── BUILD_INFO.txt / .json        ← SSID · รหัส Wi-Fi · Token (สุ่มต่อบิลด์)
├── README.md
├── tools/make_ota_manifest.py
├── ESP8266_Firmware/             ← PlatformIO · LittleFS 4M2M
│   ├── platformio.ini
│   ├── include/  config.h  secrets.h  kline.h  checksum.h  livemap.h  ecu_flash.h
│   ├── src/main.cpp
│   └── data/                     ← อัปโหลดลง LittleFS
│       ├── central.css           (L1 CORE)
│       ├── adapter.js            (L2 ADAPTER · MOTORBOY.PROJECT.GARAGE)
│       ├── skin-garage.css       (L3 SKIN)
│       └── index.html · app.js
└── Android_App_Kotlin/           ← minSdk 26 · Kotlin
    ├── app/build.gradle.kts · AndroidManifest.xml
    └── java/com/motorboy/ecu/
        WifiConnector · SecureWebViewClient · NativeBridge · OtaManager · MainActivity`;

const ESP_FEATURES = [
  ["K-Line ISO 9141-2", "10400 bps · Serial.swap() GPIO15/GPIO13 · ปลุกกล่อง 70ms LOW / 120ms HIGH · ตรวจ Echo ทุกเฟรม"],
  ["ค่าสด Table 0x11 & 0x17", "RPM · TPS · BAT · ECT · O2 · IGN · INJ — ปรับ offset/สเกลผ่าน /api/map โดยไม่ต้องแฟลชใหม่"],
  ["DTC", "อ่านและลบรหัสข้อผิดพลาด"],
  ["ดูดไฟล์ / เขียนทับ Flash", "Auto-Detect 32–384 KB · เทียบขนาดกับ ECU · สำรอง /backup_orig.bin อัตโนมัติก่อนแฟลช"],
  ["ซ่อม Checksum", "Complement 16-bit / 32-bit เลือกอัลกอริทึมจากไฟล์ต้นฉบับ"],
  ["Recovery Mode", "บล็อก 64 ไบต์ Safe-Speed · gap 2 ms · retry 6 · เขียนกลับจาก /backup_orig.bin"],
  ["Hidden SSID + 403", "ทุก Request ต้องมี X-MotorBoy-App / Token — เบราว์เซอร์ทั่วไปได้ 403 Forbidden"],
  ["OTA /update", "รับทั้ง Firmware และ LittleFS (multipart field: firmware / filesystem)"],
];

const AND_FEATURES = [
  ["Android 8–9", "WifiConfiguration + BroadcastReceiver · hiddenSSID · WPA2"],
  ["Android 10+", "WifiNetworkSpecifier + bindProcessToNetwork · ไม่ต้องกรอกรหัสผ่าน"],
  ["WebView เฉพาะแอป", "ฉีด Secret Header ให้ทุก GET ผ่าน shouldInterceptRequest · บล็อกโดเมนอื่น"],
  ["Dual-OTA", "ดาวน์โหลดไฟล์อัปเดตด้วย 4G/5G (ตรวจ SHA-256) แล้วยิงเข้า ESP8266 แบบออฟไลน์"],
  ["Micro-Haptics", "สะพาน JS ↔ Kotlin สั่นเบา ๆ ที่ 25 / 50 / 75 / 100%"],
  ["บันทึกไฟล์ .BIN", "ลง Download/MotorBoy ด้วย MediaStore"],
];

const LAYERS = [
  ["L1 CORE", "central.css", "--mb-bg #0A0A12 · --mb-brand-red #FF0033 (ป้ายแบรนด์เท่านั้น) · violet #8B5CFF · cyan #00E5FF · text #ECEAF4 · Display 40 / H1 30 / Body 16 · กริด 8px · โมชัน 280ms cubic-bezier(.34,1.4,.4,1)"],
  ["L2 ADAPTER", "adapter.js", "Namespace MOTORBOY.PROJECT.GARAGE · One Face Rule (#motorboy เดียว) · Universal Guard: NEVER_BLOCK, ผู้ช่วย 48px หลบเมื่อใกล้ 100px, ป้ายสรุปประโยคเดียวหายใน 3000ms"],
  ["L3 SKIN", "skin-garage.css", "สีเสริมงานช่าง 2 สี: --mb-project-accent-1 #FF8C00 · --mb-project-accent-2 #8E9BAE"],
];

const CMDS = `# 1) สร้างโฟลเดอร์ + .zip (สุ่มรหัสให้อัตโนมัติ)
python build_motorboy_ecu.py

# 2) บิลด์ firmware + LittleFS + APK
python build_motorboy_ecu.py --build

# 3) แฟลชลง ESP8266 ทาง USB (firmware + LittleFS)
python build_motorboy_ecu.py --upload --port COM5

# หมุนรหัสใหม่ / กำหนดเอง / เปิด OTA ผ่านเน็ต
python build_motorboy_ecu.py --new-secrets --ota-url https://your.host/motorboy/manifest.json`;

function download(name: string, text: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type: "text/x-python" }));
  a.download = name;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => {
    URL.revokeObjectURL(a.href);
    a.remove();
  }, 800);
}

function Section({ id, kicker, title, children }: { id?: string; kicker: string; title: string; children: React.ReactNode }) {
  return (
    <section id={id} className="mx-auto max-w-6xl px-5 py-20">
      <div className="mb-2 text-xs font-semibold uppercase tracking-[.2em] text-[#8E9BAE]">{kicker}</div>
      <h2 className="mb-10 text-[30px] font-bold leading-tight">{title}</h2>
      {children}
    </section>
  );
}

function Card({ title, body }: { title: string; body: string }) {
  return (
    <div className="rounded-2xl border border-white/10 bg-[#12121E] p-5">
      <div className="mb-1 font-semibold text-[#ECEAF4]">{title}</div>
      <div className="text-sm leading-6 text-[#ECEAF4]/65">{body}</div>
    </div>
  );
}

function Pulse() {
  // decorative K-Line heartbeat for the hero
  const d = useMemo(() => {
    let p = "M0 40";
    for (let i = 0; i < 6; i++) {
      const x = 20 + i * 100;
      p += ` L${x} 40 L${x + 8} 12 L${x + 16} 62 L${x + 24} 34 L${x + 32} 40`;
    }
    return p + " L640 40";
  }, []);
  return (
    <svg viewBox="0 0 640 80" className="h-16 w-full" aria-hidden>
      <defs>
        <linearGradient id="pg" x1="0" x2="1">
          <stop offset="0" stopColor="#00E5FF" stopOpacity="0" />
          <stop offset=".5" stopColor="#00E5FF" />
          <stop offset="1" stopColor="#8B5CFF" />
        </linearGradient>
      </defs>
      <path d={d} fill="none" stroke="url(#pg)" strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" strokeDasharray="1400" strokeDashoffset="1400">
        <animate attributeName="stroke-dashoffset" from="1400" to="0" dur="3.2s" repeatCount="indefinite" />
      </path>
    </svg>
  );
}

export default function App() {
  const [showSrc, setShowSrc] = useState(false);
  const lines = builderSrc.split("\n").length;

  return (
    <div className="min-h-screen bg-[#0A0A12] text-[#ECEAF4]" style={{ fontFamily: '"Noto Sans Thai","Sarabun",system-ui,sans-serif' }}>
      {/* hero */}
      <header className="relative overflow-hidden border-b border-white/5">
        <div className="pointer-events-none absolute -top-40 left-1/2 h-[480px] w-[900px] -translate-x-1/2 rounded-full bg-[#8B5CFF]/15 blur-[120px]" />
        <div className="relative mx-auto max-w-6xl px-5 pb-20 pt-16">
          <span className="inline-block rounded-md bg-[#FF0033] px-2 py-1 text-[13px] font-extrabold tracking-[.14em] text-white">MOTORBOY</span>
          <h1 className="mt-6 max-w-3xl text-[40px] font-bold leading-[1.1] tracking-tight sm:text-6xl">
            ECU Ecosystem <span className="text-[#00E5FF]">V4.1</span>
          </h1>
          <p className="mt-5 max-w-2xl text-lg leading-8 text-[#ECEAF4]/70">
            ESP8266 Firmware + Android Native App ในแพ็กเกจเดียว — K-Line Honda, ดูดและเขียน Flash พร้อมซ่อม Checksum,
            โหมดกู้ชีพกล่อง, Hidden Wi-Fi เฉพาะแอป และ UI ที่ให้ช่างฝึก “สังเกต” ด้วยจุดสัญญาณ 7px แทนป๊อปอัปเตือน
          </p>
          <div className="mt-9 flex flex-wrap gap-3">
            <a
              href={zipUrl}
              download="MotorBoy_ECU_Ecosystem_V4.1.zip"
              className="inline-flex min-h-12 items-center rounded-xl bg-[#8B5CFF] px-6 font-semibold text-white transition-transform duration-[280ms] ease-[cubic-bezier(.34,1.4,.4,1)] active:scale-95"
            >
              ดาวน์โหลด .zip (ชุดตัวอย่าง)
            </a>
            <button
              onClick={() => download("build_motorboy_ecu.py", builderSrc)}
              className="inline-flex min-h-12 items-center rounded-xl border border-[#00E5FF] px-6 font-semibold text-[#00E5FF] transition-transform duration-[280ms] ease-[cubic-bezier(.34,1.4,.4,1)] active:scale-95"
            >
              ดาวน์โหลด build_motorboy_ecu.py
            </button>
            <a href="#demo" className="inline-flex min-h-12 items-center rounded-xl border border-white/10 px-6 font-semibold text-[#ECEAF4]/80">
              ดูเดโม UI ↓
            </a>
          </div>
          <p className="mt-4 max-w-2xl text-sm text-[#8E9BAE]">
            .zip นี้เป็นชุดตัวอย่าง รหัส Wi-Fi/Token ถูกเปิดเผยสาธารณะ — ใช้งานจริงให้รันสคริปต์เองเพื่อสุ่มรหัสของคุณ
          </p>
          <div className="mt-12 max-w-3xl opacity-90">
            <Pulse />
          </div>
        </div>
      </header>

      <Section id="demo" kicker="Live demo" title="หน้าจอช่างที่ทำงานจริง (จำลอง API)">
        <Preview />
      </Section>

      <div className="border-y border-white/5 bg-[#0D0D17]">
        <Section kicker="Architecture" title="2 ส่วนหลัก · แพ็กเกจเดียว">
          <div className="grid gap-10 lg:grid-cols-2">
            <div>
              <h3 className="mb-4 text-lg font-bold text-[#FF8C00]">ESP8266 Firmware</h3>
              <div className="grid gap-3">{ESP_FEATURES.map(([t, b]) => <Card key={t} title={t} body={b} />)}</div>
            </div>
            <div>
              <h3 className="mb-4 text-lg font-bold text-[#FF8C00]">Android App (Kotlin · minSdk 26)</h3>
              <div className="grid gap-3">{AND_FEATURES.map(([t, b]) => <Card key={t} title={t} body={b} />)}</div>
            </div>
          </div>
        </Section>
      </div>

      <Section kicker="MotorBoy Central V4.1 Balanced" title="สถาปัตยกรรม UI 3 ชั้น">
        <div className="grid gap-4 md:grid-cols-3">
          {LAYERS.map(([n, f, b]) => (
            <div key={n} className="rounded-2xl border border-white/10 bg-[#12121E] p-6">
              <div className="text-xs font-bold tracking-[.18em] text-[#8B5CFF]">{n}</div>
              <div className="mb-3 mt-1 font-mono text-sm text-[#00E5FF]">{f}</div>
              <p className="text-sm leading-6 text-[#ECEAF4]/70">{b}</p>
            </div>
          ))}
        </div>
        <div className="mt-8 grid gap-4 md:grid-cols-2">
          <Card title="Calm Technology · Zero Alert Fatigue" body="ไม่มีป๊อปอัปซ้ำซาก ใช้จุดสัญญาณ 7px ขอบบน (ตำแหน่งเดียวกับนาฬิกา/แบต/Wi-Fi ของมือถือ) เพื่อฝึกให้ช่างสังเกตความพร้อมเอง และใช้ “กดค้าง” แทนหน้าต่างยืนยันสำหรับปุ่มอันตราย" />
          <Card title="Sequential Action Beacon" body="วงแสงส้มนำสายตาไปที่ ‘ตรวจเช็ก/ซ่อม Checksum’ ก่อน เมื่อผ่านแล้วจึงย้ายไปที่ ‘แฟลชลงกล่อง’ — ครั้งละหนึ่งปุ่มเท่านั้น" />
          <Card title="ลายเซ็นวิศวกรรมของ AI #1 · K-Line Heartbeat" body="เส้นชีพจรวาดจากเวลาตอบกลับจริงของ ECU (timestamp จาก ESP8266): กล่องเงียบเส้นนิ่งสนิท · ตอบไวเต้นสม่ำเสมอ · ตอบช้าเตี้ยสีม่วง ช่างรู้สึกถึง‘ชีวิต’ ของกล่องโดยไม่ต้องอ่าน Log" />
          <Card title="ลายเซ็นวิศวกรรมของ AI #2 · Tactile Progress" body="ที่ 25 / 50 / 75 / 100% ของการเขียน Flash หรือกู้ชีพ แสงเปลี่ยนจังหวะและมือถือสั่นเป็นรูปแบบเฉพาะ (1, 2, 3 ครั้ง และยาวปิดท้าย) รับรู้ความคืบหน้าได้โดยไม่ต้องจ้องจอ" />
        </div>
      </Section>

      <div className="border-y border-white/5 bg-[#0D0D17]">
        <Section kicker="Package" title="โครงสร้างไฟล์ & วิธีใช้">
          <div className="grid gap-8 lg:grid-cols-2">
            <pre className="overflow-x-auto rounded-2xl border border-white/10 bg-[#07070D] p-5 font-mono text-[12.5px] leading-6 text-[#ECEAF4]/80">{TREE}</pre>
            <div className="space-y-6">
              <pre className="overflow-x-auto rounded-2xl border border-white/10 bg-[#07070D] p-5 font-mono text-[12.5px] leading-6 text-[#00E5FF]">{CMDS}</pre>
              <div className="rounded-2xl border border-[#FF8C00]/30 bg-[#FF8C00]/5 p-5 text-sm leading-7 text-[#ECEAF4]/80">
                <b className="text-[#FF8C00]">ตรวจสอบก่อนใช้กับรถจริง</b>
                <ul className="mt-2 list-disc space-y-1 pl-5">
                  <li>ตัวเฟิร์มแวร์คอมไพล์ผ่านด้วย PlatformIO (nodemcuv2) และสร้างอิมเมจ LittleFS ได้</li>
                  <li>คำสั่งอ่าน/เขียน Flash (<code>0x7B/0x7C/0x7D</code>) และ offset ข้อมูลสด เป็นค่ามาตรฐานของโปรเจกต์ ต้องตรงกับ Kernel/ECU รุ่นของคุณ — แก้ที่ <code>config.h</code> / <code>/api/map</code></li>
                  <li>ทดสอบบนกล่องสำรองและใช้เครื่องชาร์จคงที่ทุกครั้ง</li>
                </ul>
              </div>
            </div>
          </div>
        </Section>
      </div>

      <Section kicker="Source" title="build_motorboy_ecu.py">
        <p className="mb-4 text-[#ECEAF4]/70">
          สคริปต์เดียว ({lines.toLocaleString()} บรรทัด) ใช้เฉพาะ Python standard library — ฝังซอร์สทุกไฟล์ สุ่มรหัส ตรวจ JS syntax สร้าง .zip และเรียก PlatformIO / Gradle ให้
        </p>
        <button
          onClick={() => setShowSrc((s) => !s)}
          className="mb-4 min-h-12 rounded-xl border border-white/10 bg-white/5 px-5 font-semibold transition-transform duration-[280ms] ease-[cubic-bezier(.34,1.4,.4,1)] active:scale-95"
        >
          {showSrc ? "ซ่อนซอร์ส" : "ดูส่วนหัวของสคริปต์"}
        </button>
        {showSrc && (
          <pre className="max-h-[560px] overflow-auto rounded-2xl border border-white/10 bg-[#07070D] p-5 font-mono text-[12px] leading-5 text-[#ECEAF4]/80">
            {builderSrc.split("\n").slice(0, 60).join("\n") + "\n…"}
          </pre>
        )}
      </Section>

      <footer className="border-t border-white/5 py-10 text-center text-sm text-[#8E9BAE]">
        MotorBoy ECU Ecosystem V4.1 · การแฟลช ECU มีความเสี่ยง ใช้เฉพาะกับกล่องที่คุณมีสิทธิ์ดัดแปลงตามกฎหมาย
      </footer>
    </div>
  );
}
