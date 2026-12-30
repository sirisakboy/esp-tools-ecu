# MotorBoy ECU Ecosystem — Code Review (อัปเดต)

- Branch: `arena/fb5675fa-esp-tools-ecu` (จาก `4fc3af0`)
- วันที่รีวิว: 2026-12-28 (อัปเดต 2026-12-29)
- ขอบเขต: ESP8266 firmware (`ecu_src/ESP8266_Firmware`), Android app (`ecu_src/Android_App_Kotlin`), เว็บ UI (`ui_v2`, `data/index.html`), builder/generator (`gen/`, `build_motorboy_ecu.py`), CI (`.github/workflows/ci.yml`), เอกสาร (`docs/`, README)

> รีวิวฉบับนี้แทนที่รีวิวก่อนหน้า (ที่เขียนว่า firmware/APK ยังไม่ได้ compile) ตอนนี้ CI คอมไพล์ได้แล้ว ดูหลักฐานในหัวข้อ 2

## อัปเดต 2026-12-29: เปลี่ยนการตั้งค่าครั้งแรกเป็น OTG (breaking)

- **ตั้งค่าครั้งแรก / แก้ Wi-Fi / รีเซ็ตกล่อง ทำผ่าน USB (OTG) จากแอปเท่านั้น** — ลบ flow เดิม (AP เปิด `MB-SETUP`, รหัสตั้งค่า, `POST /api/setup`) ออกทั้งหมด → ปิดข้อ N4 และ N5 ด้านล่าง
- กล่องรองรับ 2 บทบาท Wi-Fi: `ap` (ตัวส่ง = ปล่อย Wi-Fi เอง) / `sta` (ตัวรับ = เข้า Wi-Fi ของผู้ใช้, สั่งค้นหาเครือข่ายได้) / `auto` (ค่าเริ่มต้น, ทำทั้งสองอย่าง + mDNS `motorboy-<id>.local`)
- แก้ค่า/รีเซ็ตกล่องที่ตั้งค่าแล้วต้องใช้ **token ปัจจุบัน** → เสียบ OTG ด้วยเครื่องอื่นยึดกล่องไม่ได้; ข้อจำกัดที่ยอมรับ: เจ้าของลืม token จะรีเซ็ตเองไม่ได้ (เคสฉุกเฉินเป็นงานแยก)
- โปรโตคอลสเปก: `PROVISIONING_OTG.md` (root) · เฟิร์มแวร์: `provision.h` (record "MBK2") + `otgService()` ใน `main.cpp` · แอป: `OtgProvisioner.kt` (+ dependency `usb-serial-for-android`)
- ทดสอบใหม่ใน host harness: scenario **G/H** (provision round-trip, record เสีย → กลับสถานะโรงงาน, ตรวจ validation) — รันด้วย `tests/firmware_host/run.sh` และ CI job `host-harness`
- **Breaking:** record EEPROM เก่า ("MBK1") ไม่ถูกอ่านอีก — กล่องที่เคยตั้งค่าด้วยเฟิร์มแวร์เก่าจะกลับสู่สถานะโรงงานหลังอัปเดต (ตั้งค่าใหม่ผ่าน OTG) · แอปเวอร์ชันเก่าใช้กับเฟิร์มแวร์นี้ไม่ได้

### Deep review รอบที่ 2 (2026-12-29) — บั๊กที่จับได้และแก้แล้ว

| รหัส | ระดับ | เรื่อง | ที่อยู่ |
|---|---|---|---|
| R1 | **High** | Provision response ไม่ได้แนบ `ap.pass` — เมื่อผู้ใช้เว้นว่าง (ให้กล่องสุ่ม) แอปบันทึกรหัสว่าง ทำให้ `CredentialStore.load()` ล้มและติดหน้าตั้งค่าตลอด | `main.cpp` `otgHandleLine` + `MainActivity.otgProvision` |
| R2 | **High** | โหมด `sta` ใช้ไม่ได้: แอปไม่รู้ IP กล่องบน Wi-Fi บ้าน (`staIp` ว่างตลอด) → ค้นหาด้วย mDNS (NsdManager `motorboy-*.local`) และใช้เป็น fallback เมื่อจับ AP กล่องไม่ได้ด้วย | `MainActivity.discoverBox()` |
| R3 | **High** | Backup ก่อนลบแฟลชไม่ถูกตรวจความครบถ้วน (`copyFile` ไม่เช็กผล + ไม่เทียบขนาด) — ถ้า copy ล้มเหลวจะลบแฟลชด้วย backup ที่ไม่ครบ = กู้ไม่ได้ | `ecu_flash.h` `copyFile()`→bool, `backupOk()` ก่อนเข้าเฟส Erase |
| R4 | Medium | OTA ยอมรับ manifest ที่ไม่มี sha256 (H5) → **บังคับ** ปฏิเสธไฟล์ที่ไม่มี sha256 | `OtaManager.download()` |
| R5 | Medium | `Ecu.open()` ส่ง header token ออก LAN อื่นเมื่อไม่ได้ bind network → อนุญาต default network เฉพาะโหมด `sta` (host ไม่ใช่ AP address) | `Ecu.kt` |
| R6 | Low | CI build (ไม่ผ่าน builder) รายงานเวอร์ชันเป็น literal `@@VERSION@@` → `cfg::versionString()` แปลงเป็น `0.0.0-dev` | `config.h`, `main.cpp` |
| R7 | Low | `/api/download` ไม่เช็ก `job.busy()` → ได้ไฟล์ครึ่ง ๆ กลางงาน | `main.cpp` `apiDownload` |

## 0. ความคืบหน้านับจากรีวิวก่อนหน้า

| รหัส | เรื่อง | สถานะ | หลักฐาน / หมายเหตุ |
|---|---|---|---|
| H1 | ลบแฟลชทั้งที่ไม่รู้ขนาดของ ECU | **แก้แล้ว** | `ecu_flash.h` `doInfo()`; ทดสอบ scenario B |
| H2 | ตรวจแบตระหว่างเขียนไม่ได้ | **แก้บางส่วน** | `jobBatteryOk()` อ่านแบตแทรกในงาน; ยังต้องยืนยันบนฮาร์ดแวร์ (ดู N-ข้อ 6) |
| H3 | ไม่มี verify หลังเขียน | **แก้แล้ว** | เฟส Verify; scenario C |
| H4 | stack buffer overflow ใน `exchange()` | **แก้แล้ว** | template รับความจุ; scenario F (ASan) |
| H5 | OTA: sha256 ไม่บังคับ, ไม่มี signature | **ยังเปิด** | `OtaManager.kt` ยังข้ามการตรวจถ้าไม่มี `sha256` (ดู N3) |
| H6 | `?token=`, token/Wi-Fi ฝังใน APK | **แก้แล้ว** | token/SSID/รหัสไม่อยู่ใน firmware/APK อีกแล้ว (provisioning); `?token=` ถูกตัดออกจาก firmware และ UI; R8 ยังปิดอยู่ (M6) |
| H7 | `npm run build` ไม่ผ่าน | **แก้แล้ว** | CI job `web` ผ่าน |
| M1 | generator drift | **แก้แล้ว** | `gen/embed.py` + CI job `generator` ผ่าน |
| M2 | workflow Android ไม่ทำงาน | **แก้แล้ว** | ลบ `Android_App_Kotlin/.github/` ที่ไม่ถูกเรียกใช้; job `android` อยู่ใน `ci.yml` ที่ root |
| M3 | ไม่มี `.gitignore` ที่ root | **แก้แล้ว** | `.gitignore` |
| M4 | builder ไม่ validate `--ota-url` | **แก้แล้ว** | ตรวจด้วย regex: ต้องเป็น `https://` ไม่มีช่องว่าง/เครื่องหมายคำพูด/แบ็กสแลช |
| M5 | ZIP รวมความลับ | **ยังเปิด** | ตอนนี้ `BUILD_INFO` มีเฉพาะรหัสตั้งค่า (ไม่มี SSID/รหัส/token) แต่ยังต้องเตือนก่อนแชร์ |
| M6 | APK ใช้ debug key, ไม่ minify | **ยังเปิด** | `app/build.gradle.kts` |
| M7 | `LittleFS.format()` อัตโนมัติ | **ยังเปิด** | `main.cpp` `setup()` |
| M8 | polling ถี่เกินไป | **ยังเปิด** | `app.js` / UI |
| M9 | `handleStatic` ใช้ blacklist | **ยังเปิด** | ควรเปลี่ยนเป็น whitelist |
| L1–L8 | คุณภาพโค้ด/เอกสาร | **บางส่วน** | L5, L7, L8 ดีขึ้นจากการเขียนเอกสารรอบนี้; ที่เหลือยังเปิด |

## 1. ข้อค้นพบใหม่ (รอบนี้)

| รหัส | ระดับ | เรื่อง | สถานะ |
|---|---|---|---|
| N1 | **High** (การใช้งาน) | Firmware demo (`MB_DEMO`) สามารถ OTA ลงกล่อง ECU จริงได้ — ไม่มีตัวบอกประเภท (variant) ใน manifest/firmware จึงอาจทำให้เครื่องจริงแสดงค่าจำลองโดยไม่รู้ตัว | **ยังเปิด** — แนะนำ: เพิ่ม `variant` ใน manifest และให้ firmware ปฏิเสธ OTA ที่ variant ไม่ตรงกับตัวเอง |
| N2 | Medium | builder `--build` จะเลือก `gradlew` ทั้งที่ไม่มี `gradle-wrapper.jar` (ไฟล์ binary ไม่ได้ถูกฝังในแพ็กเกจ) | **แก้แล้ว** — ใช้ wrapper เฉพาะเมื่อมี jar, ไม่งั้นใช้ `gradle` ที่ติดตั้งในเครื่อง |
| N3 | Medium | OTA: sha256 เป็น optional (ยังเปิดจาก H5) และไม่มี signature; manifest กับไฟล์ไบนารีอยู่ที่เดียวกัน (GitHub) | **ยังเปิด** |
| N4 | Medium | ตั้งค่าครั้งแรก: token ถูกส่งกลับใน response ของ `POST /api/setup` ผ่าน AP แบบเปิด (`MB-SETUP`) — ผู้ที่อยู่ใกล้และดักแพ็กเกตได้ในช่วงนั้นเห็น token | **แก้แล้ว (2026-12-29)** — ตั้งค่าผ่าน USB/OTG เท่านั้น ค่าลับไม่เดินทางบน Wi-Fi อีก |
| N5 | Medium (การใช้งาน) | ไม่มีการรีเซ็ต/ตั้งค่าใหม่ — ถ้าเจ้าของคนแรกหายไป หรือเปลี่ยนโทรศัพท์ ต้องแฟลชใหม่ | **แก้แล้ว (2026-12-29)** — รีเซ็ต/ตั้งค่าใหม่ผ่าน OTG (ต้องมี token เดิม; เคสลืม token เป็นข้อจำกัดที่ยังเปิด — อภิปรายแยก) |
| N6 | Low | `CredentialStore` เก็บ token ใน SharedPreferences แบบ plain text (ไม่เข้ารหัส; เครื่อง root อ่านได้) | **ยังเปิด** — `allowBackup=false` ป้องกัน backup บนคลาวด์แล้ว |
| N7 | Low | `/update` และ `/api/upload` ตรวจสิทธิ์ใน handler (ถูกต้อง แต่เสี่ยงเมื่อมีคนเพิ่ม route ใหม่) | **ยังเปิด** — แนะนำให้ย้ายการตรวจไปที่ระดับ `server.on` เหมือน `route()` |
| N8 | Low | ค่าที่ตั้งเอง: `/api/status` ใช้ `DynamicJsonDocument(1024)` และ `apiSetup` ใช้ `384`; ยังไม่เคยวัดขนาดจริงกับ `ArduinoJson` | **ยังเปิด** |
| N9 | Low | repo จะโตจาก demo ทุก commit (ไฟล์ LittleFS ~2 MB ต่อการ publish; บีบอัดได้บางส่วน) | **ยังเปิด** — แนะนำย้ายไปเก็บที่ GitHub Releases |
| N10 | Medium (เอกสาร/ความเข้าใจ) | ขีดจำกัดแบตมี 2 ค่า: เฟิร์มแวร์บล็อกที่ **≤ 11.5 V**, UI ล็อกการเขียนที่ **< 12.2 V** (เจตนาให้ UI เข้มกว่า) แต่เอกสารเดิมไม่ได้อธิบายทั้งคู่ | **แก้เอกสารแล้ว** (คู่มือและ README ของ firmware) |
| N11 | Medium (ตรวจสอบ) | ทางเลือกออปโต้: `HARDWARE_PINS.md` ยังไม่เลือกรุ่น — PC817 ช้าเกินไปสำหรับ 10.4 kbps, ต้องเลือก 6N137/HCPL-2601 (ยืนยันจาก datasheet ก่อน) | **ยังเปิด** |
| N12 | Medium | Checksum mapping (ขนาดไฟล์ → อัลกอริทึม, offset) ยังไม่ได้ตรวจกับ dump ECU จริง | **ยังเปิด** — ต้องยืนยันก่อนเขียนเท่านั้น |

## 2. หลักฐานการตรวจ (รอบนี้)

| การตรวจ | ผล |
|---|---|
| CI `5f33982` (การเปลี่ยน provisioning + Android + builder) | **success** — รวม job `firmware` (PlatformIO compile `nodemcuv2`), `android` (Gradle `assembleDebug`), `web`, `generator`, `host-harness` |
| CI `2004461` (demo firmware) | ดูผลล่าสุดใน PR (job `demo-firmware` ยังไม่เคยรันจนกว่าจะ merge เข้า main) |
| `tests/firmware_host/run.sh` | ผ่าน (scenario A–F) |
| UI: `run.cjs`, `run_live.cjs`, `run_lowbat.cjs`, `run_health.cjs`, `buttons.cjs`, `run_ota.cjs` | ผ่านทั้งหมด (ทดสอบรอบก่อนหน้า ก่อนเพิ่ม demo; ไม่ได้แก้ UI ในรอบนี้) |
| builder: `--no-zip`, ตรวจ `setup.json`, ตรวจ `--ota-url` ผิด | ผ่าน |
| `gen/embed.py` ซ้ำสองรอบ | ผลเหมือนกัน (idempotent) |
| `publish_demo.py` ดึงเวอร์ชันจาก `platformio.ini` | ได้ `demo-0.1.0` |

**ข้อจำกัด:** ไม่ได้ทดสอบบนฮาร์ดแวร์จริง (ESP8266 + L9637D + ECU Honda), ไม่ได้ทดสอบ Wi-Fi/OTA บนมือถือจริง, layout ของ header ที่ 320–360 px ยังไม่ได้เห็นภาพจริง (ไม่มี browser ในสภาพแวดล้อมตรวจ)

## 3. จุดแข็งที่ควรคงไว้

- ทุก endpoint ของ API และไฟล์ static ต้องมี header `X-MotorBoy-App` (เทียบแบบ constant-time)
- Token/Wi-Fi ถูกสร้างบนอุปกรณ์จาก hardware RNG และเก็บใน EEPROM แยกจาก LittleFS (OTA ไม่ลบ)
- `Ecu.network` + `bindProcessToNetwork` บังคับให้ทราฟฟิกไป `192.168.4.1` ผ่าน Wi-Fi ของกล่องเท่านั้น
- `network_security_config` ปิด cleartext ทั้งหมดยกเว้น IP ของ AP; `allowBackup=false`; `allowFileAccess=false`
- การแฟลชทำทีละบล็อก (cooperative) ให้ web server ตอบสนองได้; มี abort, สำรอง `/backup_orig.bin` อัตโนมัติ, Recovery ใช้บล็อกเล็ก, ปุ่มเขียนต้องกดค้าง
- OTA ตรวจ SHA-256 ระหว่างดาวน์โหลด และแยกขั้นตอนดาวน์โหลด (อินเทอร์เน็ต) ออกจากการ push (ออฟไลน์)
- CI ตรวจ drift ของ generator และตรวจว่า harness ยังจับบั๊ก H1–H4 บน header เดิมได้

## 4. ลำดับการแก้ที่แนะนำ

1. **ก่อนใช้กับรถจริง:** N11, N12, และ H2 (ยืนยันบนฮาร์ดแวร์ทั้งหมด), การป้องกันขั้วกลับ/LI (ดู `docs/HARDWARE_PINS.md`)
2. **ความปลอดภัยของ OTA:** N1 (variant guard), H5/N3 (sha256 บังคับ + signature)
3. **ความปลอดภัยของการตั้งค่า:** ~~N4 (ช่องทาง token), N5 (รีเซ็ต)~~ แก้แล้วด้วย OTG (ดูหัวข้อ "อัปเดต 2026-12-29") · N6 (เข้ารหัส) ยังเปิด
4. **ความเสถียร:** M7 (format อัตโนมัติ), M9 (whitelist), N7, N8
5. **ประสบการณ์ใช้งาน:** M8 (polling), แถบ DEMO ในหน้าเว็บ (ข้อมูล `demo` มีใน `/api/status` แล้ว), ข้อความแจ้งเตือนแบต (N10 ในคู่มือ)
6. **Repo/Release:** M5, M6, N9
