# MotorBoy ECU Ecosystem V@@VERSION@@

แพ็กเกจเดียว 2 ส่วน:

| โฟลเดอร์ | หน้าที่ |
|---|---|
| `ESP8266_Firmware/` | PlatformIO (C++ / LittleFS 4M2M) — K-Line ISO 9141-2, Flash engine, Hidden-SSID AP, OTA |
| `Android_App_Kotlin/` | แอป Native (minSdk 26) — เชื่อม Wi-Fi อัตโนมัติ, WebView เฉพาะแอป, Dual-OTA |
| `tools/make_ota_manifest.py` | สร้าง `manifest.json` สำหรับระบบอัปเดตผ่านอินเทอร์เน็ต |

**ไม่มีค่าลับใน firmware หรือ APK**
* การตั้งค่าครั้งแรกและการรีเซ็ต ทำผ่าน **USB (OTG) จากแอปเท่านั้น** — โปรโตคอลอยู่ที่ `PROVISIONING_OTG.md` (root ของ repo)
* ตอนตั้งค่า แอปเลือกบทบาท Wi-Fi ให้กล่อง: `auto` = ปล่อย Wi-Fi ตัวเอง (ตัวส่ง) **+** เข้า Wi-Fi ของผู้ใช้ (ตัวรับ, สั่ง `scan` ให้กล่องค้นหาเครือข่ายได้), `ap` = ปล่อย AP อย่างเดียว, `sta` = เข้า Wi-Fi เดิมอย่างเดียว
* ECU สุ่ม SSID / รหัส Wi-Fi / Token เอง เก็บใน EEPROM (แยกจาก LittleFS จึงไม่หายตอน OTA) แล้วรีสตาร์ท
* แก้ค่า Wi-Fi ทีหลังหรือรีเซ็ตกล่องที่ตั้งค่าแล้ว ต้องส่ง **token ปัจจุบัน** ผ่าน OTG (กล่องที่ถูกขโมยไปรีเซ็ตด้วยเครื่องอื่นไม่ได้)
* แอปเก็บค่าที่ได้รับไว้ใน preferences ส่วนตัวของแอป (`allowBackup=false`)

## 1) ฮาร์ดแวร์

```
ESP8266 GPIO15 (TX)  ──► L9637D ขา 4 (TX)
ESP8266 GPIO13 (RX)  ◄── L9637D ขา 1 (RX)
L9637D ขา 6 (K) ──► 510 Ω ไป VS  และ ──► ขา K-Line ของ ECU Honda (ขั้วต่อ DLC)
12V รถ ──► L9637D ขา 7 (VS)  |  บั๊กคอนเวอร์เตอร์ ──► 3.3V ให้ ESP8266 และ L9637D ขา 3 (VCC)  |  GND ร่วมกัน
⚠ ห้ามใช้ 5V กับ VCC: ขา RX/TX อ้างอิง VCC และ GPIO ของ ESP8266 รับได้เพียง 3.3V
⚠ L9637D ขา 8 คือ LI (ไม่ใช่ CEN) และขา 2 คือ LO — ดู docs/HARDWARE_PINS.md
```

* ใช้ L9637D เท่านั้น (ตาม datasheet ST) ถ้าเปลี่ยนชิป ต้องตรวจ pinout ใหม่
* ตัว transceiver ส่ง Echo ของ TX กลับมาที่ RX (`cfg::ECHO_EXPECTED = true`) เฟิร์มแวร์ตรวจ Echo ทุกเฟรม
* GPIO15 ต้องเป็น LOW ตอนบูต ECU อาจเห็นพัลส์ต่ำสั้น ๆ ตอนจ่ายไฟ — ควรจ่ายไฟบอร์ดให้บูตเสร็จก่อนต่อสาย K
* ใช้ `Serial1` (GPIO2) เป็นช่อง Debug เพราะ UART0 ถูกใช้โดย K-Line

## 2) ESP8266 Firmware

```bash
cd ESP8266_Firmware
pio run -t upload          # เฟิร์มแวร์
pio run -t uploadfs        # เว็บ UI (LittleFS: data/)
```

* Wi-Fi: โหมดที่เลือกตอนตั้งค่า (auto = AP+STA / ap / sta), WPA2, ช่อง 6, สูงสุด 2 เครื่อง, AP ที่ IP `192.168.4.1`
* ความปลอดภัย: **ทุก Request** (รวมไฟล์สถิตและ `/update`) ต้องมี Header `X-MotorBoy-App: <token>`
  มิฉะนั้นตอบ `403 Forbidden` — ไม่รับ token ใน URL อีกแล้ว ไม่มี endpoint สำหรับตั้งค่าบน Wi-Fi แล้ว (ตั้งผ่าน OTG เท่านั้น)
* โหมด auto/sta: เมื่อกล่องต่อ Wi-Fi ของผู้ใช้ได้ จะประกาศ `motorboy-<id>.local` ผ่าน mDNS บนเครือข่ายนั้นด้วย
* ตั้งค่าครั้งแรก/รีเซ็ต: ผ่าน USB (OTG) — กล่องที่ยังไม่ตั้งค่าจะรอที่ USB ตลอด กล่องที่ตั้งแล้วเปิดหน้าต่างบริการ 5 วินาทีหลังบูต (ดู `PROVISIONING_OTG.md`)
* Wake-up: ไบต์ `0x00` ที่ 129 baud = 69.8 ms LOW ตามด้วย ~120 ms HIGH แล้วกลับ 10400 bps
  จากนั้น `FE 04 72 8C` → `72 05 00 F0 99`
* Live data: Table `0x11` / `0x17` (RPM, TPS, BAT, ECT, O2, IGN, INJ) — ตัวแปลงค่าปรับได้ผ่าน `POST /api/map`
  (เก็บใน `/livemap.json`) โดยไม่ต้องแฟลชเฟิร์มแวร์ใหม่
* Flash: Auto-Detect ขนาดไฟล์ 32/48/64/96/128/192/256/384 KB, ตรวจเทียบขนาดกับ ECU,
  Checksum อัตโนมัติ (SUM16 / SUM32 complement — เลือกจากไฟล์ `/backup_orig.bin` ถ้ามี)
* ก่อนแฟลชครั้งแรกระบบสำรองไฟล์เดิมไว้ที่ `/backup_orig.bin` อัตโนมัติ
* Recovery Mode: เขียน `/backup_orig.bin` กลับด้วยบล็อก 64 ไบต์ มี gap ระหว่างไบต์ 2 ms และ retry 6 ครั้ง
* เฟิร์มแวร์บล็อกแฟลชเมื่อแบตรถ ≤ 11.5 V หรือไม่มีข้อมูลสดจาก ECU
* หน้าเว็บ (UI) ล็อกปุ่มเขียนเมื่อแบต < 12.2 V (เข้มกว่าเฟิร์มแวร์โดยเจตนา)
* OTA: `POST /update` แบบ multipart — ฟิลด์ `firmware` = สเก็ตช์, ฟิลด์ `filesystem` = ภาพ LittleFS

### โปรโตคอลที่ต้องยืนยันกับ ECU รุ่นของคุณ

คำสั่งวินิจฉัยมาตรฐาน (init / Table / DTC) อยู่ใน `include/config.h` ส่วนคำสั่งอ่าน-เขียน Flash
(`0x7B` session, `0x7C` read block, `0x7D` write block) เป็น **MotorBoy block protocol** ที่ต้องตรงกับ
Kernel/Bootloader ที่รันอยู่บน ECU เป้าหมาย และ offset/สเกลของข้อมูลสด (`include/livemap.h`) เป็นค่าเริ่มต้น
ควรเทียบกับ ECU จริงบนโต๊ะทดสอบก่อนใช้งานกับรถลูกค้า ทุกค่าเปลี่ยนได้ที่ไฟล์ config เดียว

### โหมด demo (`nodemcuv2_demo`)

- `-D MB_DEMO=1`: ค่าสดเป็นค่าจำลอง, ถือว่าเชื่อมกับ ECU แล้ว, ตั้งค่าครั้งแรกผ่าน OTG เช่นเดียวกับเครื่องจริง (ไม่มีรหัสพิเศษ)
- Flash / DTC / Dump ตอบ `501` พร้อมข้อความว่าเป็นโหมดจำลอง
- `pio run -e nodemcuv2_demo -t upload` แล้ว `-t uploadfs`
- เวอร์ชันใช้สำหรับ OTA ทดสอบ: แก้ `MOTORBOY_VERSION` ทุกครั้งที่เปลี่ยน firmware (สคริปต์ `tools/publish_demo.py` จะไม่ publish ถ้าไบนารีเปลี่ยนแต่เวอร์ชันเดิม)
- CI job `demo-firmware` build แล้ว commit ไปที่ `firmware/demo/`

### OTA

- แอปอ่าน `MB_OTA_URL` (ใน `gradle.properties`) → `manifest.json` → ดาวน์โหลดไฟล์และตรวจ SHA-256
- แอปข้ามการดาวน์โหลดถ้า `version` ไม่เปลี่ยน
- ยังไม่มี signature และ variant guard (ดู `CODE_REVIEW.md` N1, N3)

## 3) Android App

```bash
cd Android_App_Kotlin
gradle wrapper --gradle-version 8.7     # ครั้งแรกเท่านั้น (สร้าง gradlew)
./gradlew assembleRelease
# APK: app/build/outputs/apk/release/app-release.apk
```

* Android 8–9: `WifiConfiguration` + `BroadcastReceiver` · Android 10+: `WifiNetworkSpecifier` + `bindProcessToNetwork`
* ตั้งค่าครั้งแรกผ่าน **USB/OTG** (`OtgProvisioner.kt` + `usb-serial-for-android`): เลือกโหมด Wi-Fi,
  ค้นหาเครือข่ายจากกล่อง แล้วบันทึก token/AP ที่กล่องสุ่มให้ (Token เก็บในเครื่อง ไม่ฝังใน APK)
* WebView ฉีด `X-MotorBoy-App` ให้ทุก GET ผ่าน `shouldInterceptRequest` และหน้าเว็บแนบ Header เองสำหรับ POST;
  โดเมนอื่นถูกบล็อกทั้งหมด
* Dual-OTA: เมื่อมีเน็ต แอปโหลด `manifest.json` + ไฟล์ `.bin` (ตรวจ SHA-256) เก็บในเครื่อง แล้วยิงเข้า `/update`
  เมื่อเชื่อมกล่อง (ออฟไลน์) — ตั้งค่า `MB_OTA_URL` ใน `gradle.properties`

## 4) เว็บ UI (ui_v2)

- ต้นฉบับ: `ui_v2/index.html` — ไฟล์เดียว ไม่มี dependency ภายนอก ทำงานออฟไลน์
- `data/index.html` คือสำเนาที่อยู่ในภาพ LittleFS (CI ตรวจว่าเหมือนกันทุกไบต์ด้วย `cmp`)
- แท็บ: TELEMETRY (ค่าสด), HEALTH (สแกนเซ็นเซอร์ 10 วินาที), DTC, FLASHER (สำรอง/เขียน/Recovery)
- รายละเอียดการใช้งานดูที่ `docs/USER_MANUAL.md`

## ข้อควรระวัง

การแฟลช ECU มีความเสี่ยงทำให้กล่องเสียหาย ใช้เฉพาะกับกล่องและรถที่คุณมีสิทธิ์ดัดแปลงตามกฎหมายท้องถิ่น
ต่อแบตเตอรี่/เครื่องชาร์จคงที่ทุกครั้ง และทดสอบบนกล่องสำรองก่อนเสมอ
