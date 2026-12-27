import { useEffect, useMemo, useRef, useState } from "react";
import indexHtml from "./preview/index.html?raw";
import centralCss from "./preview/central.css?raw";
import skinCss from "./preview/skin-garage.css?raw";
import adapterJs from "./preview/adapter.js?raw";
import appJs from "./preview/app.js?raw";
import mockJs from "./preview/demo-mock.js?raw";

function buildSrcDoc() {
  return indexHtml
    .replace('<link rel="stylesheet" href="central.css">', () => `<style>${centralCss}</style>`)
    .replace('<link rel="stylesheet" href="skin-garage.css">', () => `<style>${skinCss}</style>`)
    .replace('<script src="demo-mock.js"></script>', () => `<script>${mockJs.replace(/<\/script/gi, "<\\/script")}</script>`)
    .replace('<script src="adapter.js"></script>', () => `<script>${adapterJs.replace(/<\/script/gi, "<\\/script")}</script>`)
    .replace('<script src="app.js"></script>', () => `<script>${appJs.replace(/<\/script/gi, "<\\/script")}</script>`);
}

type Opt<T> = { label: string; value: T };

function Seg<T extends string | number | boolean>({
  title,
  options,
  value,
  onChange,
}: {
  title: string;
  options: Opt<T>[];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div>
      <div className="mb-2 text-xs uppercase tracking-widest text-[#8E9BAE]">{title}</div>
      <div className="flex flex-wrap gap-2">
        {options.map((o) => (
          <button
            key={String(o.value)}
            onClick={() => onChange(o.value)}
            className={
              "min-h-10 rounded-xl border px-3 text-sm font-semibold transition-all duration-[280ms] ease-[cubic-bezier(.34,1.4,.4,1)] active:scale-95 " +
              (o.value === value
                ? "border-[#00E5FF] bg-[#00E5FF]/10 text-[#00E5FF]"
                : "border-white/10 bg-white/5 text-[#ECEAF4]/80 hover:border-white/25")
            }
          >
            {o.label}
          </button>
        ))}
      </div>
    </div>
  );
}

export default function Preview() {
  const ref = useRef<HTMLIFrameElement>(null);
  const srcDoc = useMemo(buildSrcDoc, []);
  const [mode, setMode] = useState("fast");
  const [bat, setBat] = useState(12.62);
  const [phone, setPhone] = useState(80);
  const [night, setNight] = useState(false);

  const send = (k: string, v: unknown) => ref.current?.contentWindow?.postMessage({ mb: "demo", k, v }, "*");

  useEffect(() => send("mode", mode), [mode]);
  useEffect(() => send("bat", bat), [bat]);
  useEffect(() => send("phone", phone), [phone]);
  useEffect(() => send("night", night), [night]);

  const sync = () => {
    send("mode", mode);
    send("bat", bat);
    send("phone", phone);
    send("night", night);
  };

  return (
    <div className="grid items-start gap-10 lg:grid-cols-[400px_1fr]">
      <div className="mx-auto w-full max-w-[400px]">
        <div className="rounded-[44px] border border-white/10 bg-[#050509] p-3 shadow-[0_30px_80px_rgba(139,92,255,.25)]">
          <div className="overflow-hidden rounded-[34px] border border-white/5">
            <iframe
              ref={ref}
              title="MotorBoy ECU Garage demo"
              srcDoc={srcDoc}
              sandbox="allow-scripts"
              onLoad={() => setTimeout(sync, 300)}
              className="block h-[740px] w-full bg-[#0A0A12]"
            />
          </div>
        </div>
      </div>

      <div className="space-y-7">
        <div>
          <h3 className="text-2xl font-bold">ลองเล่น UI จริงของช่าง (โหมดจำลอง ESP8266)</h3>
          <p className="mt-2 text-[#ECEAF4]/70">
            นี่คือไฟล์ <code className="text-[#00E5FF]">data/</code> ชุดเดียวกับที่แฟลชลง LittleFS — มีเพียง{" "}
            <code>demo-mock.js</code> ที่จำลอง API ของกล่อง ลองกด “เชื่อมต่อกล่อง” → เลือกไฟล์ .BIN ขนาด 32–384 KB →
            “ตรวจเช็ก/ซ่อม Checksum” → กดค้างที่ “แฟลชลงกล่อง” แล้วดูแสงนำสายตาย้ายปุ่มตามลำดับ
          </p>
        </div>

        <Seg
          title="K-Line Heartbeat · การตอบสนองของ ECU"
          value={mode}
          onChange={setMode}
          options={[
            { label: "ตอบไว", value: "fast" },
            { label: "ตอบช้า", value: "slow" },
            { label: "กล่องเงียบ", value: "silent" },
          ]}
        />
        <Seg
          title="จุดสัญญาณแบตรถ"
          value={bat}
          onChange={setBat}
          options={[
            { label: "12.6 V · พร้อม", value: 12.62 },
            { label: "11.8 V · ต่ำ", value: 11.8 },
            { label: "11.2 V · วิกฤต", value: 11.2 },
          ]}
        />
        <Seg
          title="จุดสัญญาณแบตมือถือ"
          value={phone}
          onChange={setPhone}
          options={[
            { label: "80%", value: 80 },
            { label: "30%", value: 30 },
            { label: "10%", value: 10 },
          ]}
        />
        <Seg
          title="จุดสัญญาณเวลา"
          value={night}
          onChange={setNight}
          options={[
            { label: "กลางวัน", value: false },
            { label: "หลัง 23:00 น.", value: true },
          ]}
        />

        <div className="rounded-2xl border border-white/10 bg-white/[.03] p-5 text-sm leading-7 text-[#ECEAF4]/80">
          <div className="mb-2 font-semibold text-[#ECEAF4]">จุดสัญญาณ 7px มุมขวาบน (ซ้าย → ขวา)</div>
          <ol className="list-decimal space-y-1 pl-5">
            <li><b>เวลา</b> — กะพริบส้มนุ่ม ๆ หลัง 23:00 น.</li>
            <li><b>แบตรถ</b> — ฟ้านิ่ง &gt;12.1V · ส้มกะพริบเมื่อต่ำ · แดงกะพริบ ≤11.5V (ห้ามแฟลช ปุ่มถูกล็อก)</li>
            <li><b>แบตมือถือ</b> — ฟ้านิ่ง &gt;35% · ส้มกะพริบ · แดงกะพริบ ≤15%</li>
            <li><b>การเชื่อมต่อ</b> — กะพริบขณะจับสัญญาณ · ฟ้านิ่งเมื่อท่อข้อมูลเสถียร</li>
          </ol>
        </div>
      </div>
    </div>
  );
}
