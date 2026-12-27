# 1) สร้างโฟลเดอร์ + .zip (สุ่มรหัสให้อัตโนมัติ)
python build_motorboy_ecu.py

# 2) บิลด์ firmware + LittleFS + APK (ใช้เทคนิค CI/CD Run แทน) 
python build_motorboy_ecu.py --build

# 3) แฟลชลง ESP8266 ทาง USB (firmware + LittleFS)
python build_motorboy_ecu.py --upload --port COM5

# หมุนรหัสใหม่ / กำหนดเอง / เปิด OTA ผ่านเน็ต
python build_motorboy_ecu.py --new-secrets --ota-url https://your.host/motorboy/manifest.json
