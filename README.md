# MotorBoy ECU Ecosystem — DocTor S.1

ระบบวินิจฉัย K-Line สำหรับ ECU Honda: กล่อง ESP8266 + L9637D, แอป Android, และหน้าเว็บที่อยู่ในกล่อง

## เริ่มต้นอย่างรวดเร็ว

```bash
# 1) สร้างโฟลเดอร์ + zip (ไม่มีค่าลับถูกสร้างตอนบิลด์)
python build_motorboy_ecu.py

# 2) บิลด์ firmware + LittleFS + APK (ต้องมี PlatformIO และ Gradle)
python build_motorboy_ecu.py --build

# 3) แฟลชลง ESP8266 ทาง USB (firmware + LittleFS)
python build_motorboy_ecu.py --upload --port COM5

# ตั้งค่า URL สำหรับ OTA ผ่านอินเทอร์เน็ต
python build_motorboy_ecu.py --new-secrets --ota-url https://your.host/motorboy/manifest.json
```

**ตั้งค่าครั้งแรก (บังคับใช้ OTG):** เสียบกล่องเข้ากับมือถือด้วยสาย OTG แล้วเปิดแอป MotorBoy —
แอปเลือกโหมด Wi-Fi ให้กล่องได้: **กล่องปล่อย Wi-Fi เอง (ตัวส่ง)** / **กล่องเข้า Wi-Fi ของเรา (ตัวรับ — สั่งให้กล่องค้นหาเครือข่ายรอบตัวได้)** /
**อัตโนมัติทั้งสองแบบ (ค่าเริ่มต้น)** จากนั้นกล่องจะสุ่มชื่อ Wi-Fi, รหัส และ token ของตัวเอง
รายละเอียดโปรโตคอลอยู่ที่ [`PROVISIONING_OTG.md`](PROVISIONING_OTG.md)
รีเซ็ตกล่อง / แก้ค่า Wi-Fi ทีหลังก็ทำผ่าน OTG ด้วย (ต้องใช้ token ของเจ้าของเดิม)

## เอกสาร

- [`PROVISIONING_OTG.md`](PROVISIONING_OTG.md) — สเปกการตั้งค่า/รีเซ็ตผ่าน OTG (สำหรับทีมแอป)
- [`docs/USER_MANUAL.md`](docs/USER_MANUAL.md) — คู่มือการใช้งาน (ติดตั้ง, ตั้งค่า, ใช้งาน, OTA, โหมด demo)
- [`CODE_REVIEW.md`](CODE_REVIEW.md) — ผลการรีวิวโค้ดและข้อจำกัดที่ยังเปิด
- [`ecu_src/README.md`](ecu_src/README.md) — รายละเอียดทางเทคนิคของ firmware และแอป
- [`docs/HARDWARE_PINS.md`](docs/HARDWARE_PINS.md) — แผนผังขา ESP8266 และ L9637D
- [`docs/ECU_SPEC_TODO.md`](docs/ECU_SPEC_TODO.md) — สเปก checksum, Recovery, Read Flash, HEALTH_CHECK

## สำคัญ

- ไม่มีค่าลับ (Wi-Fi/token) ใน firmware หรือ APK — กล่องสุ่มค่าเหล่านี้เองตอนตั้งค่าครั้งแรกผ่าน OTG
- โหมด demo (`nodemcuv2_demo`) ใช้ทดสอบแอปและ OTA เท่านั้น ห้ามใช้กับรถจริง (ตั้งค่าผ่าน OTG เช่นเดียวกับเครื่องจริง)
- การเขียน ECU จริงยังไม่ได้ยืนยันบนฮาร์ดแวร์ ทดสอบบนโต๊ะก่อนเสมอ
