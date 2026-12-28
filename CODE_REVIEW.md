# MotorBoy ECU Ecosystem — Code Review (branch `arena/96630e74-esp-tools-ecu`, base `db7341a`)

> สถานะ: รีวิวเท่านั้น ยังไม่ได้แก้ไขโค้ด (ไฟล์นี้ยังไม่ได้ commit)

## 0. สถานะการแก้ (อัปเดตล่าสุด, ยังไม่ commit)

| รายการ | สถานะ | หลักฐาน |
|---|---|---|
| H1 ไม่รู้ขนาดแฟลชแล้วยังลบ | แก้แล้ว | `ecu_flash.h` `doInfo()`; ทดสอบ scenario B |
| H2 ตรวจแบตไม่ได้ระหว่างเขียน | แก้แล้ว (มีข้อจำกัด ดูด้านล่าง) | `doErase()`, `doWrite()`, `jobBatteryOk()` ใน `main.cpp`; scenario D, E |
| H3 ไม่มี verify หลังเขียน | แก้แล้ว | เฟส `Verify` ใหม่ใน `ecu_flash.h`; scenario C |
| H4 buffer overflow ใน `exchange()` | แก้แล้ว | `request()`/`tx()` เป็น template รับความจุจากขนาด array; scenario F (ASan) |
| H7 `vite build` ไม่ผ่าน | แก้แล้ว | `gen/make_sample_zip.py` + `prebuild`/`predev`; `npm run build` ผ่าน |
| M1 builder ไม่ตรงกับ generator | แก้แล้ว | `gen/embed.py` ซิงก์ `src/assets` |
| M3 ไม่มี `.gitignore` | แก้แล้ว | `.gitignore` ที่ root |
| H5, H6, M2, M4–M9, L1–L8 | ยังไม่แก้ | — |

**การทดสอบ:** `tests/firmware_host/run.sh` ใช้ simulated K-line ECU และ LittleFS mock พร้อม ASan/UBSan. ค่าเดิมของ header ล้มเหลวในทุกกรณีที่ควรล้มเหลว (B: ลบ ECU ทั้งที่ไม่รู้ขนาด, C: รายงานสำเร็จทั้งที่ข้อมูลผิด, D/E: ไม่หยุดเมื่อแบตต่ำ, F: stack-buffer-overflow). ค่าใหม่ผ่านทั้ง 6 กรณี.

**ข้อจำกัดที่ยังต้องยืนยันบนฮาร์ดแวร์จริง (Bench):**
- H2 อ่านตาราง `0x11` ระหว่าง flash session เพื่อเช็กแบต (เฉพาะก่อนลบ และทุก 16 บล็อกระหว่างเขียน). ยังไม่ทราบว่า ECU ยอมรับคำสั่งนี้ระหว่าง session หรือไม่
- H3 ต้องการให้ ECU อ่านกลับด้วย `0x7C` ได้ระหว่าง flash session
- โค้ดฝั่ง ESP8266 ยัง **ไม่ได้ compile** ด้วย PlatformIO (toolchain อยู่นอก allowlist). ทดสอบเฉพาะตรรกะด้วย host harness

## 1. สรุปภาพรวม

โปรเจกต์มีแนวคิดด้านความปลอดภัยที่ดี (แยก HTTP ตาม token, ผูก Wi-Fi กับ process, บล็อก cleartext ยกเว้น IP ของ AP,
ยืนยันด้วยกดค้าง, สำรองไฟล์ก่อนแฟลช, ตรวจ SHA-256 ของ OTA) แต่มี **ความเสี่ยงสูงในส่วนแฟลช ECU** และ
**เว็บ UI build ไม่ผ่านในสถานะปัจจุบัน** ควรแก้ก่อนนำไปใช้กับรถจริง

| ระดับ | จำนวน | ความหมาย |
|---|---|---|
| High | 7 | ความปลอดภัยของการแฟลช/ความสมบูรณ์ของข้อมูล, buffer overflow, build พัง |
| Medium | 9 | โครงสร้าง build/CI, ความปลอดภัยเชิงออกแบบ, ความน่าเชื่อถือ |
| Low | 8 | คุณภาพโค้ด, ความสะอาดของ repo |

## 2. สิ่งที่ตรวจและผลลัพธ์

| การตรวจ | ผล |
|---|---|
| `python -m py_compile build_motorboy_ecu.py` | ผ่าน |
| `npm ci` + `npx tsc --noEmit` | ผ่าน |
| `npx vite build` | **ไม่ผ่าน** — `Could not resolve "./assets/MotorBoy_ECU_Ecosystem_V4.1.zip?url"` (ไฟล์ไม่มีใน repo). เมื่อใส่ไฟล์จำลองชั่วคราว build ผ่าน (ยืนยันว่าสาเหตุคือไฟล์นี้เพียงอย่างเดียว) |
| `node --check data/adapter.js`, `data/app.js` | ผ่าน |
| `gen/embed.py` สร้าง builder ใหม่แล้วเทียบกับ root | **ไม่ตรงกัน** — root มี `gradle.properties` และ `secrets.h` ที่ไม่มีใน `ecu_src/` |
| เทียบ `src/preview/*` กับ `ecu_src/.../data/*` | ตรงกัน ยกเว้น `index.html` (เพิ่ม demo-mock และ title) ซึ่งตั้งใจไว้ |
| Firmware (PlatformIO) / APK (Gradle) | **ยังไม่ได้ compile** — toolchain ดาวน์โหลดจากนอก allowlist ของ sandbox |

## 3. ข้อค้นพบ

### High

**H1. การแฟลชอาจดำเนินต่อโดยไม่รู้ขนาดแฟลชของ ECU** — `ecu_flash.h:157`, `:167`
`if (flashSize_ && flashSize_ != imgSize_)` จะข้ามการตรวจเมื่อ ECU ไม่ตอบ `7B 03` (`flashSize_ == 0`).
ถ้ามี `/backup_orig.bin` อยู่แล้ว โค้ดจะไปขั้น `beginEnter()` → **ลบแฟลชแล้วเขียนไฟล์ที่ขนาดอาจไม่ตรงกับกล่อง**.
ข้อเดียวกันใช้กับ Recovery.
*แก้:* ถ้า `flashSize_ == 0` ให้ `fail()` ทุกกรณีที่เป็น Flash/Recovery และตรวจ `flashSize_ == imgSize_` เท่านั้นที่ผ่าน.

**H2. ตรวจแบตเตอรี่ไม่ได้ทำระหว่างเขียน** — `main.cpp:483`, `main.cpp:115`
`livePoll()` ถูกปิดระหว่าง job ทำงาน ดังนั้น `liveData.val[BAT]` ค้างค่าตอนเริ่ม → การเช็ก `BAT_CRIT_V` ระหว่างลบ/เขียนไม่มีผลจริง
ถ้าแบตตกระหว่างเขียน ECU อาจค้างกลางทาง.
*แก้:* อ่านแรงดันแบตใน job (เช่น table 0x11 สลับกับบล็อกเขียน) และ abort/หยุดเมื่อ ≤ `BAT_CRIT_V` ก่อนขั้น Erase/Write ทุกบล็อก.

**H3. ไม่มีการตรวจสอบหลังเขียน (read-back / hash)** — `ecu_flash.h:276-281`
`doFinish()` ไม่ตรวจผลลัพธ์ของ `SUB_FINISH` และตั้งสถานะ `Done` เสมอ. ไม่มีขั้นตอนอ่านกลับเพื่อเทียบกับไฟล์ต้นทาง.
*แก้:* เพิ่มเฟส Verify (อ่านกลับทั้งภาพ เทียบ SHA-256 หรือ checksum ที่ ECU คำนวณได้) ก่อนประกาศสำเร็จ และถือว่า Finish ที่ไม่มีคำตอบเป็น "ยังไม่ยืนยัน".

**H4. Stack buffer overflow ใน `exchange()`** — `kline.h:167`
`memcpy(out, r + 2, outLen)` โดย `outLen` สูงสุด ~247 ไบต์ แต่ผู้เรียกส่ง buffer ขนาดเล็ก:
`kline.h:92` (`p[96]`), `kline.h:76` (`out[64]`), `main.cpp:217` (`out[64]`), `main.cpp:240` (`out[16]`),
`ecu_flash.h:146` (`out[32]`), `:229/:239/:260/:277` (`out[16]`).
เฟรมที่ checksum ผ่าน (เช่นสัญญาณรบกวนที่ผ่านการตรวจ sum ได้ ~1/256) ก็ทำให้เขียนทะลุ stack ได้.
*แก้:* ส่ง `capacity` เข้า `request()`/`exchange()` แล้ว reject เมื่อ `outLen > capacity`.

**H5. OTA ยืนยันความถูกต้องแบบไม่บังคับ และไม่มี signature** — `OtaManager.kt:139`, `main.cpp` (`otaData`)
`if (sha.isNotBlank() && ...)` → manifest ที่ไม่มี `sha256` จะถูกรับโดยไม่ตรวจ. ฝั่ง ESP ไม่ตรวจ signature ของ firmware/FS เลย
(รับทุกภาพที่ผ่าน token).
*แก้:* บังคับ `sha256` ใน manifest, เพิ่ม signature (เช่น Ed25519 โดยฝัง public key ใน APK และตรวจบนแอป และ/หรือบนเฟิร์มแวร์), และบังคับ `https://` ใน `MB_OTA_URL`.

**H6. ความปลอดภัยเชิงออกแบบอ่อน และ token รั่วได้ง่าย** — `main.cpp:56`, `build.gradle.kts:31`
- `?token=` ใน query string → ค่าลับจะถูกเก็บใน log/ประวัติของเบราว์เซอร์/proxy.
- Token และรหัส Wi-Fi ถูกฝังใน `BuildConfig` ของ APK และ **ไม่ได้เปิด R8/minify** → ดึงออกมาได้ด้วยการ decompile.
- ทุกเครื่องที่มีแอปใช้ WPA2 PSK เดียวกัน ดังนั้นผู้ที่มี PSK ถอดรหัสทราฟฟิก HTTP (cleartext) ของผู้อื่นที่อยู่ใน AP เดียวกันได้ในทางทฤษฎี → token ที่ส่งเป็น header ไม่ได้ให้การป้องกันที่แท้จริง.
*แก้:* ตัด `?token=` ออก; ทำ pairing ต่ออุปกรณ์ (คีย์รายเครื่อง) หรือ HMAC ของ request + nonce; หมุน token ได้; อัปเดตเอกสารให้ระบุ threat model ตรงๆ.

**H7. เว็บ UI build ไม่ผ่าน** — `src/App.tsx:3`
อ้างอิง `src/assets/MotorBoy_ECU_Ecosystem_V4.1.zip` ที่ไม่มีใน repo (มีแค่ `build_motorboy_ecu.py.txt`). ผลคือ `npm run build` ล้มเหลว.
*แก้:* สร้าง zip ระหว่าง build (script ก่อน `vite build`) หรือเอาปุ่มดาวน์โหลดออก.

### Medium

**M1. Source of truth ไม่ชัด (generator drift)** — `gen/embed.py`, `build_motorboy_ecu.py`, `src/assets/build_motorboy_ecu.py.txt`, `ALL-Version/build_motorboy_ecu.py`
- `gen/embed.py` สร้าง builder ไม่ตรงกับ root (ขาด `gradle.properties` และ `secrets.h` ที่ root ฝังอยู่แต่ไม่มีต้นทางใน `ecu_src/`).
- มีสำเนา builder หลายชุด (root, `src/assets/*.txt`, ALL-Version ซึ่งเก่ากว่าและต่างกันมาก).
*สถานะ:* **แก้แล้ว (ยังไม่ commit)** — ย้ายเทมเพลต 2 ไฟล์ไปไว้ใน `gen/builder_template.py`, ให้ `gen/embed.py` เขียน `src/assets/build_motorboy_ecu.py.txt` ด้วย. ตอนนี้ `embed.py` ให้ผลลัพธ์ตรงกับ root และ builder รัน self-check ผ่าน (35 ไฟล์). ยังเหลือ ALL-Version ซึ่งควรย้ายเข้า archive.

**M2. GitHub Actions ไม่ทำงาน** — `ecu_src/Android_App_Kotlin/.github/workflows/android.yml`
GitHub อ่าน workflow เฉพาะ `.github/workflows/` ที่ root ของ repo. ไฟล์นี้จึงไม่ถูกรัน. นอกจากนี้ CI ไม่มี `gradle.properties` (ไม่มีค่า secret) และ `gradle wrapper` ไม่ได้ commit.
*แก้:* ย้ายไปที่ root พร้อม `working-directory`, ใช้ GitHub Secrets สร้าง `gradle.properties` และ commit wrapper.

**M3. ไม่มี `.gitignore` ที่ root** — ระหว่างรีวิว `node_modules/` และ `__pycache__/` โผล่เป็น untracked ทันที.
*แก้:* เพิ่ม `.gitignore` (node_modules, dist, __pycache__, motorboy_out, .pio, build).

**M4. Builder ไม่ validate `--ota-url`** — ค่าถูก render เข้า `gradle.properties` และ `buildConfigField` โดยตรง. URL ที่มี `"` หรือช่องว่างจะทำให้ Gradle/Java พัง, และ http ก็ผ่าน.
*แก้:* validate ด้วย regex (`^https://[^\s"]+$`).

**M5. ZIP ที่สร้างรวมความลับ** — `make_zip()` รวม `BUILD_INFO.txt/.json` และ `secrets.h` เข้า zip. เว็บ (`App.tsx`) บอกว่า zip ตัวอย่าง "รหัส Wi-Fi/Token ถูกเปิดเผยสาธารณะ" ซึ่งขัดกับคำเตือนใน README ("ห้ามเผยแพร่").
*แก้:* เพิ่ม flag `--share` ที่ตัดความลับออก หรือให้ผู้ใช้ยืนยันก่อนสร้าง zip ที่มีความลับ.

**M6. APK ใช้ debug key และไม่ minify** — `app/build.gradle.kts:31`
`assembleRelease` ถูกเซ็นด้วย debug key และ `isMinifyEnabled = false`. เหมาะสำหรับทดสอบเท่านั้น.
*แก้:* ใช้ keystore ของโปรเจกต์ (อ่านจาก env/secrets) และเปิด R8 (แม้จะไม่ได้ซ่อนความลับทั้งหมด).

**M7. `LittleFS.format()` อัตโนมัติเมื่อ mount ไม่ได้** — `main.cpp:451`
ถ้า mount ล้มเหลวชั่วคราว จะ format ทั้ง partition รวมถึง `/backup_orig.bin` (ไฟล์กู้ชีพ) โดยไม่แจ้งเตือน.
*แก้:* ลอง mount ซ้ำ, แจ้งสถานะให้ UI, และเตือนก่อน format.

**M8. Polling ถี่เกินไปสำหรับ ESP8266 ตัวเดียว** — `app.js` (`pollStatus` 500 ms + `pollLive` 260 ms)
ประมาณ 6 request/วินาทีที่ต้องสร้าง JSON ใหม่ทุกครั้ง บน MCU ที่ทำงาน single-thread.
*แก้:* รวมเป็น endpoint เดียว หรือใช้ WebSocket/SSE; ลดความถี่เมื่อไม่มีการเชื่อมต่อ.

**M9. `handleStatic` ใช้ blacklist ในการกรองไฟล์** — `main.cpp` (`handleStatic`) กรองเฉพาะ `..`, `.bin` และ `/livemap.json`. ไฟล์ LittleFS อื่นที่ไม่ได้คาดไว้จะถูก serve ได้ทั้งหมด (ตอนนี้ยังไม่พบไฟล์อันตรายใน data/).
*แก้:* ใช้ whitelist ของไฟล์ที่ serve ได้ (index.html, app.js, adapter.js, central.css, skin-garage.css).

### Low

- **L1** `kline.h` — ตัวแปร `b` ไม่ได้ใช้ (`(void)b`) ลบออก.
- **L2** `app.js:258`, `:262` — ใช้ `innerHTML` สร้างรายการ DTC; ใช้ `textContent` (แม้ค่าจะเป็นตัวเลขอยู่แล้ว).
- **L3** `SecureWebViewClient.kt` — `HttpURLConnection` ของ GET ไม่ถูก `disconnect()`.
- **L4** `OtaManager.download()` — ไฟล์ `.part` ไม่ถูกลบเมื่อเกิด exception ที่ไม่ใช่ SHA mismatch.
- **L5** `build.gradle.kts` — `versionCode = 41` เขียนมือ; เวอร์ชันกระจาย (`4.1.0`, `V4.1`, `V4_2` ใน ALL-Version). ควรมาจากแหล่งเดียว.
- **L6** repo มี zip/binary ~1.1 MB ใน `ALL-Version/` และ `motorboy-ecu-ecosystem-development.zip` (ไฟล์ต้นแบบมี placeholder ไม่ใช่ความลับจริง) — ย้ายไป Releases หรือ archive.
- **L7** `ecu_src/README.md` มี placeholder `@@VERSION@@` และ root `README.md` สั้นมาก (มีแค่คำสั่ง) — ควรมี README หลักที่อธิบาย architecture, setup, และ threat model.
- **L8** `config.h` include `secrets.h` ที่ไม่มีใน repo (ตั้งใจ แต่ไม่ได้เขียนไว้) — ควรระบุใน README ว่าโค้ดคอมไพล์ได้เฉพาะผ่าน builder.

## 4. จุดแข็งที่ควรคงไว้

- เปรียบเทียบ token แบบ constant-time (`tokenEquals`) และ 403 ทุก route รวมไฟล์ static.
- `Ecu.network` + `bindProcessToNetwork` ทำให้ traffic ไป 192.168.4.1 ผ่าน Wi-Fi ของกล่องเท่านั้น.
- `network_security_config` ปิด cleartext ทั้งหมดยกเว้น IP ของ AP; `allowBackup=false`; `allowFileAccess=false`.
- Flash engine ทำทีละบล็อก (cooperative) ทำให้ web server ตอบสนองระหว่างงานยาว; มี abort และแจ้งเตือนเมื่อยกเลิกกลางการเขียน.
- สำรอง `/backup_orig.bin` อัตโนมัติ, Recovery mode ใช้บล็อกเล็กและ gap, UI ใช้กดค้างเพื่อยืนยันการเขียน.
- ตรวจ SHA-256 ของไฟล์ OTA ขณะดาวน์โหลด และแยก dual-OTA (อินเทอร์เน็ต → ออฟไลน์).
- JSON ใช้ `StaticJsonDocument`/`DynamicJsonDocument` พร้อมตรวจ error ของ `deserializeJson`.

## 5. ลำดับการแก้ที่แนะนำ

1. **ความปลอดภัยการแฟลช (ก่อนใช้กับรถจริง):** H1, H2, H3, H4 — ทดสอบบนโต๊ะด้วยกล่องสำรองและ ECU จำลอง.
2. **ความสมบูรณ์ของ OTA:** H5 (บังคับ sha256 + signature + https).
3. **Token/ความลับ:** H6 (ตัด `?token=`, เริ่มวางแผน pairing, เปิด R8).
4. **Build และ repo:** H7, M1, M2, M3 — ทำให้ `npm run build` และ CI ผ่านจริง.
5. **ความน่าเชื่อถือและ UX:** M4–M8.
6. **คุณภาพและเอกสาร:** Low ทั้งหมด.

## 6. ข้อจำกัดของการรีวิวนี้

- ไม่ได้ compile firmware (PlatformIO) และ APK (Gradle) เพราะ toolchain อยู่นอก allowlist ของ sandbox.
- โปรโตคอล `0x7B/0x7C/0x7D` (MotorBoy block protocol), จังหวะ wake-up 70 ms/120 ms, และ offset ของ live data **ไม่สามารถยืนยันได้จากโค้ด** — ต้องทดสอบกับ ECU จริง (README ของโปรเจกต์ระบุไว้แล้ว).
- ไม่ได้ทดสอบ Wi-Fi/WebView บนอุปกรณ์จริง.
