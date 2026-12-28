# UI/UX Prompt — Honda K-Line ECU Diagnostic & Flasher (ปรับปรุงแล้ว)

เอกสารนี้คือ prompt ฉบับปรับปรุงสำหรับหน้า `index.html` โดยอิงจากเฟิร์มแวร์จริงใน
`ecu_src/ESP8266_Firmware/src/main.cpp` และ `include/` (ณ branch `arena/96630e74-esp-tools-ecu`)
ส่วนที่ prompt เดิมขัดกับเฟิร์มแวร์หรือขาดข้อมูลถูกแก้ไว้ด้านล่าง

## 0. สิ่งที่เปลี่ยนจาก prompt เดิม (และเหตุผล)

| หัวข้อ | prompt เดิม | ปรับเป็น | เหตุผล |
|---|---|---|---|
| การสื่อสาร | WebSocket `ws://<host>/ws` | **REST polling** (`fetch`) | เฟิร์มแวร์ไม่มี `/ws`; มี `/api/status`, `/api/live?since=`, ฯลฯ |
| อัปโหลด | `POST /upload` | **`POST /api/upload`** field `file` | ตาม `main.cpp` และ `app.js` |
| การยืนยันตัวตน | (ไม่ระบุ) | header `X-MotorBoy-App: <token>` เท่านั้น (ไม่มี `?token=`) | ทุก request รวมไฟล์ static ต้องมี token; Android ส่ง token ผ่าน `window.MotorBoyNative.token()` |
| Speed / Gear / IAT / MAP | แสดงใน UI | แสดง **N/A** จนกว่าจะมี driver | เฟิร์มแวร์ decode เฉพาะ `rpm, tps, bat, ect, o2, ign, inj` (`livemap.h`) |
| แบตเตอรี่ SAFE | ≥ 12.2 V | **คงไว้ที่ 12.2 V สำหรับ UI** | UI เข้มกว่าเฟิร์มแวร์ (เฟิร์มแวร์บล็อกที่ ≤ 11.5 V) ไม่ลดความปลอดภัย |
| ขนาดไฟล์ .bin | 32/48/64/128/256/384 KB | **32/48/64/96/128/192/256/384 KB** | `checksum.h` `sizeSupported()` รองรับ 8 ขนาด prompt ขาด 96 และ 192 |
| ชื่อรุ่น ECU | Auto-detect ชื่อรุ่น | แสดง **ECU ID (hex)** + ช่องชื่อรุ่นที่ว่าง | เฟิร์มแวร์ส่ง `link.id` เป็น hex; ยังไม่มีตารางแมปรุ่น |
| คำอธิบาย DTC | sensor + OBD text | แสดงรหัส + สถานะ; **คำอธิบายว่างจนกว่าจะมีตาราง** | เฟิร์มแวร์ส่งเฉพาะ `{code, active}` |
| ปุ่ม Connect | (ไม่มี) | เพิ่มการเชื่อมต่อ ECU (แตะ status pill) | เฟิร์มแวร์ต้องเรียก `/api/connect` และ `/api/livemode` ก่อนมี live data |
| Demo | สร้างข้อมูลจำลอง | คงไว้ + สลับเข้า demo เมื่อเปิดจาก `file://` หรือ link หลุด 3 ครั้ง | ตามที่ขอ |
| Recovery | (ไม่มี) | **ยังไม่ใส่** (ตัดสินใจรอ) | เฟิร์มแวร์มี `recovery=1` แต่ต้องทดสอบบนโต๊ะก่อน |
| โหมดตรวจเซ็นเซอร์ | (ไม่มี) | **เพิ่มแท็บ HEALTH** (แท็บที่ 4) | ผู้ใช้ขอ เฟิร์มแวร์ยังไม่มี HEALTH_CHECK จึงทำการประเมินจากข้อมูล live ที่มี |

## 1. Visual system (Cyber-Racing Motorsport HUD)

- พื้นหลัง `#090c10` พร้อม carbon-fiber pattern และเส้นกริดเทเลเมทรีบาง ๆ
- การ์ด `#11161f`, เส้นขอบ 1px `#1e2838`, แถบซ้ายสี cyan
- สี: Cyan `#00f0ff` = telemetry ที่ active; Racing Red `#ff2a4b` = วิกฤต/ลบ; Amber `#ffb800` = คำเตือนที่จัดเก็บ; Emerald `#00e676` = ผ่าน/ปลอดภัย
- ฟอนต์: sans-serif สำหรับป้ายกำกับ, monospace (Consolas / Courier New) สำหรับตัวเลข, hex, baud, และ log
- Sticky top bar: ชื่อแบรนด์ + status pill (จุดกะพริบ) ซึ่งแตะเพื่อเชื่อมต่อ ECU
- Fixed bottom tab bar: `TELEMETRY`, `DTC CODES`, `FLASHER`, `HEALTH`
- เคารพ `prefers-reduced-motion`; ปุ่มใหญ่ ≥ 44 px

## 2. Screens

**View 1 — TELEMETRY**
- Hero: semicircle SVG tachometer 0–14,000 RPM, gradient cyan→amber→red, ตัวเลข RPM ขนาดใหญ่
- Sub-strip: `SPEED (km/h)` [N/A], `GEAR` [N/A], `IGNITION ADVANCE (°)` [ค่าจริง]
- Grid 2 คอลัมน์: `TPS (%)` + progress bar, `ECT (°C)` + progress bar, `IAT (°C)` [N/A], `BATTERY (V)`, `INJECTOR (ms)`, `MAP (kPa) / O2 (V)` [MAP = N/A, O2 = ค่าจริง]

**View 2 — DTC CODES**
- Header แสดงจำนวน fault ที่ active
- การ์ดรายการ: `CURRENT` (แดง, active), `STORED` (amber, inactive), `CLEAN` (เขียว, ไม่มีรหัส)
- ปุ่ม `CLEAR DTC CODES` สีแดงเรืองแสง ต้องยืนยันก่อน; ปุ่ม `REFRESH / READ CODES` แบบ outline

**View 4 — HEALTH (ตรวจเซ็นเซอร์)**
- ปุ่ม `RUN HEALTH SCAN` เก็บข้อมูล live 10 วินาที แสดง progress
- ผลรายเซ็นเซอร์: `OK` (เขียว), `DEGRADED` (amber, เสื่อม/น่าสงสัย), `FAULT` (แดง, เสียหรือวงจรขาด/ลงกราวด์), `NO DATA` (ฟ้า, ยังประเมินไม่ได้)
- รายการ: สัญญาณ RPM, แบตเตอรี่ (ดับ/ติดเครื่อง), TPS (ค้าง), ECT (ค่าสุดขอบ), O2 (ไม่สวิง/ค่าเกินช่วง), IGN, INJ, การเชื่อมต่อ K-Line (อัตราผิดพลาด), IAT และ MAP (N/A จนกว่าเฟิร์มแวร์จะส่งค่า)
- ต้องทำขณะเครื่องติด เพื่อให้ TPS และ O2 มีข้อมูลพอ; ถ้า RPM เปลี่ยนน้อยกว่า 800 จะไม่ประเมินการค้างของ TPS
- เกณฑ์มาจากสเปกร่างและไม่ได้ยืนยันกับ ECU จริง ต้องแสดงข้อความนี้บนหน้า และเฟิร์มแวร์ไม่ได้ทำ diagnostic เอง ค่าทั้งหมดประเมินบนเบราว์เซอร์จากข้อมูล live

**View 3 — FLASHER**
- Safety header: `SAFE` ถ้าแบต ≥ 12.2 V; `LOW BATT LOCK` ถ้า < 12.2 V หรือไม่มีข้อมูลสด
- การ์ด ECU ID (hex) + ช่องชื่อรุ่น (`UNKNOWN` จนกว่าจะมีตาราง)
- Checksum/ขนาดไฟล์ badge: แสดงขนาด KB และว่ารองรับหรือไม่ จาก 8 ขนาดข้างต้น + ผลการตรวจ checksum
- Dropzone / picker สำหรับ `.bin` แสดงชื่อไฟล์และขนาดเป็น byte
- Progress bar แบบ striped animated 0–100%
- ปุ่ม `WRITE ECU FLASH` (cyan หลัก) เปิดได้เมื่อครบทุกเงื่อนไข: ไฟล์รองรับ + checksum ผ่าน + ECU เชื่อมต่อ + แบต SAFE + ไม่มีงานค้าง; มี confirm ก่อนเขียน
- ปุ่ม `READ / BACKUP ECU (.BIN)` (outline) และปุ่ม ABORT เมื่องานทำงานอยู่
- Terminal log แบบ scroll สีเข้ม บันทึกทุกการกระทำและข้อความจาก job

## 3. Architecture

- ไฟล์เดียว: CSS, SVG, JS inline ทั้งหมด **ไม่มี CDN หรือ library ภายนอก**
- `ECU_ADAPTER` เป็นโมดูลเดียวที่คุยกับ firmware มี method: `status`, `live(since)`, `connect`, `liveMode`, `readDtc`, `clearDtc`, `upload`, `checksum`, `startFlash`, `startDump`, `abort`, `downloadPath`
- `keyMap` แปลงชื่อ key ของเฟิร์มแวร์เป็นชื่อใน UI; แก้ที่เดียวถ้า `livemap.json` เปลี่ยนชื่อ
- เปลี่ยนไปใช้ backend อื่นได้โดยเขียน adapter ใหม่ที่มี method ชุดเดียวกัน
- `DEMO` ทำหน้าที่เป็น backend จำลองที่มี method ชุดเดียวกัน จึงไม่ต้องแก้ UI
- `startDemoMode()` เปิดอัตโนมัติเมื่อ `file://` หรือ network ล้มเหลว 3 ครั้งติดต่อกัน ป้าย pill แสดง `DEMO`
- ดาวน์โหลดไฟล์: ถ้ามี `window.MotorBoyNative` ใช้ `download(path, name)`; ไม่งั้นใช้ `fetch` + `Blob`
- token: อ่านจาก `window.MotorBoyNative.token()` (แอป) หรือ `sessionStorage` — ไม่รับจาก URL

## 4. ข้อกำหนดด้านความปลอดภัย (UI)

- ปุ่มเขียน Flash ต้องถูกล็อกจนกว่าจะครบเงื่อนไขทั้งหมด (ดูข้อ 2 View 3) UI ไม่ได้มาแทนการตรวจของเฟิร์มแวร์
- ปุ่ม Clear DTC ต้อง confirm ทุกครั้ง
- แสดงคำเตือน "ห้ามปิดสวิตช์กุญแจระหว่างแฟลช" ทุกครั้งก่อนเขียน
- ไม่แสดงหรือบันทึก token ใน log
- ไม่แสดงค่าที่ไม่ได้มาจาก ECU เป็นค่าจริง: ถ้าไม่มี live data ให้แสดง `—` ไม่ใช่ค่าเก่า

## 5. ข้อกำหนดที่ยังเปิดอยู่ (ต้องตัดสินใจ/ทดสอบก่อนใช้กับรถจริง)

- ตาราง map รุ่น ECU และคำอธิบาย DTC — ต้องมาจาก spec/ข้อมูลที่ยืนยันแล้วเท่านั้น
- Speed, Gear, IAT, MAP — ต้องมี driver ที่ยืนยันกับ ECU จริงก่อนจึงจะแสดงค่า
- การเปิด/ปิด Recovery บนหน้า UI
- ตัวหน้า UI นี้ยังไม่ได้แทนที่ `data/index.html` จนกว่าจะรวม OTA status card และ bridge ของ Android ให้ครบ (ดู `docs/ALL_VERSION_AUDIT.md` และ `CODE_REVIEW.md`)

## 6. Acceptance checklist

- [ ] ไม่มี request ไปยัง CDN หรือโดเมนภายนอก (ตรวจด้วย grep)
- [ ] เปิดจาก `file://` เข้าสู่ demo ได้โดยไม่ error
- [ ] ปุ่ม WRITE ปิดอยู่เมื่อ checksum ไม่ผ่าน/ขนาดไม่รองรับ/แบต < 12.2 V/ไม่มีการเชื่อมต่อ
- [ ] Clear DTC มี confirm
- [ ] RPM 0–14,000 แสดงบน gauge ถูกต้อง
- [ ] ค่าที่ไม่มีในเฟิร์มแวร์แสดง N/A ไม่ใช่ 0

## 7. สถานะการสร้าง (ณ ปัจจุบัน)

- ไฟล์: `ecu_src/ESP8266_Firmware/ui_v2/index.html` (single file, ~31 KB, ไม่มี external URL)
- ยังไม่ได้แทนที่ `data/index.html` เพราะแอป Android (`MainActivity.kt`) โหลด `/` และใช้ `window.MotorBoyNative` ดาวน์โหลดและ OTA ซึ่ง UI ใหม่ยังไม่มี OTA status card
- ก่อนแทนที่ต้องทำ: เพิ่ม OTA card และ bridge ให้ครบ, ทดสอบบนอุปกรณ์จริง, แล้วค่อยเปลี่ยน builder ให้ใช้ไฟล์นี้เป็น `data/index.html`
- ทดสอบด้วย jsdom (`tests/ui_v2/`, ดู README ในโฟลเดอร์):
  - demo บน `file://`: 26 เช็ก ผ่านทั้งหมด
  - REST จริง (mock เลียนแบบ `main.cpp`): token ถูกต้อง, ค่า live, token ผิด, link หลุดแล้วสลับเป็น demo ผ่านทั้งหมด
  - แบต 11.9 V: ป้าย `LOW BATT LOCK`, ปุ่ม WRITE ปิด ทั้งที่ไฟล์และ checksum ผ่าน ผ่านทั้งหมด
- ข้อจำกัดที่ยังเหลือ: ไม่ได้ทดสอบบนเบราว์เซอร์จริงหรือบน ESP8266 (jsdom ไม่มี layout/CSS จริง), ค่า demo ไม่ใช่ข้อมูลจริง, ยังไม่มีตาราง DTC และตารางรุ่น ECU
