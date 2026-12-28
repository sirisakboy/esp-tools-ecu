# MotorBoy ECU Ecosystem V@@VERSION@@

แพ็กเกจเดียว 2 ส่วน:

| โฟลเดอร์ | หน้าที่ |
|---|---|
| `ESP8266_Firmware/` | PlatformIO (C++ / LittleFS 4M2M) — K-Line ISO 9141-2, Flash engine, Wi-Fi station (เราเตอร์บ้าน) + UDP discovery, OTA |
| `Android_App_Kotlin/` | แอป Native (minSdk 26) — เชื่อม Wi-Fi อัตโนมัติ, WebView เฉพาะแอป, Dual-OTA |
| `tools/make_ota_manifest.py` | สร้าง `manifest.json` สำหรับระบบอัปเดตผ่านอินเทอร์เน็ต |

**ไม่มีค่าลับใน firmware หรือ APK**
* `build_motorboy_ecu.py` สร้าง **รหัสตั้งค่าครั้งเดียว (SETUP CODE)** ต่อกล่อง → เขียนเป็น `data/setup.json` ใน LittleFS และพิมพ์ไว้ที่ `BUILD_INFO.txt` (ห้ามเผยแพร่)
* ครั้งแรกที่เปิดแอป แอปจะเชื่อม Wi-Fi `MB-SETUP` (เปิดชั่วคราว) แล้วส่งรหัสนี้พร้อมชื่อ/รหัส Wi-Fi บ้าน ไปที่ `POST /api/setup` ({"code","wifiSsid","wifiPass"})
* รีเซ็ต: กดค้างปุ่ม FLASH (GPIO0) 5 วินาที ลบ Wi-Fi บ้านและ token แต่เก็บรหัสตั้งค่าไว้ ทำให้กลับไปเปิด MB-SETUP ได้
* ECU เก็บชื่อ/รหัส Wi-Fi บ้าน และ Token (สุ่มเอง) และรหัสตั้งค่า (MBK3) ใน EEPROM (แยกจาก LittleFS จึงไม่หายตอน OTA) แล้วรีสตาร์ทเข้าเราเตอร์บ้าน
* ค้นหากล่องบน LAN: แอป broadcast `MOTORBOY?` UDP พอร์ต 47808 กล่องตอบ `MOTORBOY {json}` (ชื่อ เวอร์ชัน สถานะตั้งค่า IP) ไม่มีความลับในข้อความนี้
* แอปเก็บ Token ไว้ใน preferences ส่วนตัวของแอป (`allowBackup=false`) รหัส Wi-Fi บ้านไม่ถูกเก็บในแอป

## 1) ฮาร์ดแวร์

```
ESP8266 GPIO15 (TX)  ──► R1 1 kΩ ──► L9637D ขา 4 (TX)  |  R3 4.7 kΩ จากโหนดนี้ลง GND (ดึงลงตอนบูต)
ESP8266 GPIO13 (RX)  ◄── L9637D ขา 1 (RX)
L9637D ขา 6 (K) ──► R2 510 Ω 1 W ไป VS  และ ──► ขา K-Line ของ ECU Honda (ขั้วต่อ DLC)  |  C1 100 nF จาก VS ลง GND
12V สวิตช์กุญแจ ──► F1 1A slow-blow ──► จุดแยก ──► L9637D ขา 7 (VS) และบั๊กคอนเวอร์เตอร์ (อินพุต)
จุดแยก ──► D1 TVS SMBJ18A (ขาแคโทดอยู่ฝั่ง +12V) ──► GND  (TVS ต้องอยู่หลังฟิวส์)
บั๊กคอนเวอร์เตอร์ 3.3V ──► ESP8266 และ L9637D ขา 3 (VCC)  |  GND ร่วมกัน
VCC ของ L9637D รับได้ 3-7V ตาม datasheet แต่ในวงจรนี้เลือกใช้ 3.3V เพราะระดับสัญญาณ RX/TX อ้างอิงตาม VCC ถ้าใช้ VCC 5V สัญญาณ RX จะออกมาสูงใกล้ 5V ซึ่งเกินระดับที่ GPIO13 ของ ESP8266 รับได้ (TX จาก ESP ที่ 3.3V ยังสูงกว่าขั้นต่ำ 2.5V ของ datasheet จึงไม่ใช่ปัญหาหลัก)
ขา 3V3 ของ NodeMCU/D1 mini เป็นขาออกของตัวควบคุมแรงดันบนบอร์ด ไม่ใช่ขาเข้าที่ออกแบบไว้ การป้อน 3.3V เข้าขานี้ใช้ได้ในทางปฏิบัติ แต่ห้ามป้อนพร้อมกับ USB ทางที่ตรงกับการออกแบบคือป้อน 5V เข้าขา VIN/5V
บั๊กคอนเวอร์เตอร์ต้องทนอินพุตได้อย่างน้อย 35-40 V (ตอน TVS ทำงานอินพุตเห็นแรงดันสูงสุดประมาณ 29.2 V) และจ่ายกระแสอย่างน้อย 500 mA-1 A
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

* Wi-Fi (หลังตั้งค่า): station เข้าเราเตอร์บ้าน (2.4 GHz เท่านั้น, ESP8266) IP ได้จาก DHCP ของเราเตอร์
* Wi-Fi (ตอนตั้งค่า): AP เปิด `MB-SETUP` ช่อง 6, IP `192.168.4.1`
* ความปลอดภัย: **ทุก Request** (รวมไฟล์สถิตและ `/update`) ต้องมี Header `X-MotorBoy-App: <token>`
  มิฉะนั้นตอบ `403 Forbidden` — ไม่รับ token ใน URL อีกแล้ว
* ยกเว้นเพียง `GET /api/setup/status` และ `POST /api/setup` (ใช้ได้เฉพาะตอนยังไม่ตั้งค่า; รหัสผิด 5 ครั้งล็อกจนกว่าจะรีสตาร์ท)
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

- `-D MB_DEMO=1`: ค่าสดเป็นค่าจำลอง, ถือว่าเชื่อมกับ ECU แล้ว, รหัสตั้งค่า `DEMO2026` (ไม่ใช้ `setup.json`)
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
* ผู้ใช้กรอกรหัสตั้งค่าที่พิมพ์บนกล่องเพียงครั้งเดียว หลังจากนั้นเชื่อมอัตโนมัติ (รหัสผ่าน/Token เก็บในเครื่อง ไม่ฝังใน APK)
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
