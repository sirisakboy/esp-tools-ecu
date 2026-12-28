# ตรวจ ALL-Version: มีฟีเจอร์ครบหรือไม่

ตรวจด้วยการแตกไฟล์ zip ทั้งหมดแล้ว grep ชื่อฟีเจอร์ตามสเปกใน `docs/ECU_SPEC_TODO.md` (ไม่ได้รันโค้ดเหล่านี้)

## สรุป

**ไม่มีไฟล์ใดครบทั้งหมดในตัวเดียว** ฟีเจอร์กระจายอยู่คนละไฟล์:

| ฟีเจอร์ตามสเปก | ที่พบ | สถานะจริง |
|---|---|---|
| HEALTH_CHECK (ตรรกะวิเคราะห์) | `Create-Motorboy-Ai-Th-Ecu-V4-2.py` (`runHealthCheck`) | มีโค้ดจริง แต่ **เกณฑ์ไม่ตรงสเปก** (ดูตาราง) |
| HEALTH_CHECK (UI + state) | zip `ESP8266_x5f_..._Recovery_ECU` | เฉพาะ UI; ECU จำลองให้ค่าคงที่; ของจริงคืน `wait` |
| อ่าน K-Line จริง (wake/init/T11/T17/DTC) | `Create-Motorboy-Ai-Th-Ecu-V4-2.py` (`klineExchange`, `pollHondaLiveData`) | มีโค้ดจริง ยังไม่ได้ทดสอบกับ ECU |
| Read Flash | `Create-...py` (`readFlashToBin`) และ zip Recovery | ของจริงมีใน `.py`; zip Recovery เป็นจำลอง |
| Write Flash | `Create-...py` (`executeWriteFlash`) | **อันตรายมาก** (ดูด้านล่าง) |
| Checksum 16/32-bit + CRC32 metadata | `Create-...py` (16/32-bit), zip Recovery (CRC32 + metadata + workflow) | สองฝั่งมีคนละส่วน |
| Recovery workflow (CHECK → WAKE → START) | zip Recovery | workflow และด่านครบ; drivers เป็น TODO หยุดก่อนแตะ ECU |
| ENABLE_ECU_FLASH_WRITE / ECU_SIMULATION | zip Recovery | มีแล้ว; ค่าเริ่มต้นปิดการเขียน |
| health.html / recovery.html | zip Recovery และ zip V4_1/V4_2 | มีหน้า UI |

## ข้อแตกต่างจากสเปกที่ต้องตัดสินใจ

**เกณฑ์ HEALTH_CHECK ใน `Create-...py`** เทียบกับสเปก:
- แบตดับเครื่อง: โค้ดใช้ 11.2 / 11.9 V สเปกใช้ 11.0 / 11.8 V
- แบตติดเครื่อง: สเปกระบุ < 13.0 V → warn/bad (`CHARGE_LOW`); โค้ดใช้ช่วง 13.0–15.0 V เป็นปกติ และแจ้ง `bad` เมื่อสูงเกิน 15 V (สเปกไม่มีกรณีนี้) ไม่มีระดับ `warn` แยก
- TPS เดินเบา: โค้ดใช้ 0.35–0.70 V (เกณฑ์ปกติ) สเปกใช้ 0.45–0.55 V
- TPS ค้าง, IAT, `*_OPEN` แยกชื่อ: โค้ดไม่มีตามสเปก
- ECT/MAP: ขอบ ≤0.05 / ≥4.95 V ตรงกับสเปก

**เกณฑ์ที่ควรยึด:** ยังไม่ได้ยืนยันกับ ECU จริงทั้งสองชุด ต้องเลือกหนึ่งและบันทึกเหตุผล

## ความเสี่ยงของ `executeWriteFlash` ใน `Create-...py` (ห้ามใช้กับรถจริง)

- ไม่มีขั้น Enter session, Erase หรือ Verify. ใช้คำสั่ง `0x76` ที่ไม่มีคำอธิบายในเอกสารโปรเจกต์ และไม่ตรวจคำตอบ
- ไม่มีการเช็กแบตระหว่างเขียน
- `verifyAndFixChecksum(binPath, true)` **แก้ Checksum อัตโนมัติก่อนเขียน** (`autoFix=true`) ทั้งที่สเปกให้เปิดเฉพาะเมื่อผู้ใช้เลือก
- ข้อความ log อ้างว่า "+ Verify" แต่ไม่มีโค้ด verify จริง
- ไม่ตรวจขนาดกับ ECU ก่อนเขียน (ขึ้นกับ `verifyAndFixChecksum` เท่านั้น)

ปัญหาเดียวกับ H1–H4 ใน `CODE_REVIEW.md` ยังอยู่ในไฟล์นี้ ซ้ำกับที่แก้ไปแล้วใน `ecu_src`

## ความปลอดภัยของ `Create-...py` และ zip Recovery

- ใช้ token ใน URL (`?token=MB_V42_SECRET_KEY_2026`) ทุกหน้า และ `/dump.bin?token=...` (ประเด็น H6)
- `APP_SECRET_KEY` และ `APP_TOKEN` ถูก hardcode ในไฟล์ต้นฉบับ
- `dump.bin` ถูกเสิร์ฟผ่าน token ใน URL ทั้งที่สเปกระบุให้ดาวน์โหลดผ่าน `/api/flash/read`

## คำแนะนำ

1. **ใช้ zip Recovery เป็นฐานของ workflow** (UI, ด่าน, checksum metadata, ENABLE flags) แล้วพอร์ตตรรกะ Health และ K-Line driver ที่จำเป็นจาก `Create-...py` เข้าไปโดยไม่เอา `executeWriteFlash` มาด้วย
2. **อย่าพอร์ต `executeWriteFlash` ตรง ๆ** ควรเขียน state machine ใหม่ตามแนวทางใน `ecu_src/` (ซึ่งมี H1–H4 แก้แล้ว)
3. **เลือกเกณฑ์ HEALTH_CHECK หนึ่งชุด** แล้วใส่เป็นค่าคงที่ใน `config.h` พร้อมคอมเมนต์อ้างอิง
4. ยืนยันคำสั่ง `0x76` และ `0x7B/0x7C/0x7D` กับ ECU จริงบน Bench ก่อนเปิดการเขียน
