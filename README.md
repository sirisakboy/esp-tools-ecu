# MotorBoy Central V4.1 — ESP8266 Wi-Fi ECU Tool (Garage Skin)

## สถาปัตยกรรม 3 ชั้น (MotorBoy Central V4.1 Balanced)
1. **L1 CORE (`data/central.css`):** โทเคนกลาง (`--mb-bg`, `--mb-brand-red`, `--mb-violet`, `--mb-cyan`, `--mb-text`, กริด `8px`, โมชัน `280ms`) ห้ามแก้ใน Skin
2. **L2 ADAPTER (`data/adapter.js`):** แยก Namespace `MOTORBOY.PROJECT.GARAGE`, ระบบป้องกันสร้างซ้ำ `#motorboy` (One Face Rule), และระบบป้องกันการบังปุ่มสำคัญ (Universal Guard 10 ข้อ)
3. **L3 SKIN (`data/skin-garage.css`):** สีเสริมเฉพาะงานช่าง/โรงรถ (`--mb-project-accent-1: #FF8C00`, `--mb-project-accent-2: #8E9BAE`) ถอดออกได้โดยไม่กระทบ Core

## คำสั่ง Build & Upload ด้วย PlatformIO CLI
%%LMDX_PARSER_PROTECT%%```bash
pio run -t upload
pio run -t uploadfs
%%LMDX_PARSER_PROTECT%%```
