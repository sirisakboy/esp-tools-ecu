# MotorBoy ECU Ecosystem — DocTor S.1

ระบบวินิจฉัย K-Line สำหรับ ECU Honda: กล่อง ESP8266 + L9637D, แอป Android, และหน้าเว็บที่อยู่ในกล่อง

## เริ่มต้นอย่างรวดเร็ว

```bash
# 1) สร้างโฟลเดอร์ + zip (สร้างรหัสตั้งค่าครั้งเดียวให้กล่อง ดูใน BUILD_INFO.txt)
python build_motorboy_ecu.py

# 2) บิลด์ firmware + LittleFS + APK (ต้องมี PlatformIO และ Gradle)
python build_motorboy_ecu.py --build

# 3) แฟลชลง ESP8266 ทาง USB (firmware + LittleFS)
python build_motorboy_ecu.py --upload --port COM5

# หมุนรหัสตั้งค่าใหม่ / ตั้งค่า URL สำหรับ OTA ผ่านอินเทอร์เน็ต
python build_motorboy_ecu.py --new-secrets --ota-url https://your.host/motorboy/manifest.json
```

## เอกสาร

- [`docs/USER_MANUAL.md`](docs/USER_MANUAL.md) — คู่มือการใช้งาน (ติดตั้ง, ตั้งค่า, ใช้งาน, OTA, โหมด demo)
- [`CODE_REVIEW.md`](CODE_REVIEW.md) — ผลการรีวิวโค้ดและข้อจำกัดที่ยังเปิด
- [`ecu_src/README.md`](ecu_src/README.md) — รายละเอียดทางเทคนิคของ firmware และแอป
- [`docs/HARDWARE_PINS.md`](docs/HARDWARE_PINS.md) — แผนผังขา ESP8266 และ L9637D
- [`docs/ECU_SPEC_TODO.md`](docs/ECU_SPEC_TODO.md) — สเปก checksum, Recovery, Read Flash, HEALTH_CHECK

## สำคัญ

- ไม่มีค่าลับ (Wi-Fi/token) ใน firmware หรือ APK ค่าเหล่านี้สร้างบนกล่องตอนตั้งค่าครั้งแรก
- โหมด demo (`nodemcuv2_demo`) ใช้ทดสอบแอปและ OTA เท่านั้น ห้ามใช้กับรถจริง
- การเขียน ECU จริงยังไม่ได้ยืนยันบนฮาร์ดแวร์ ทดสอบบนโต๊ะก่อนเสมอ
