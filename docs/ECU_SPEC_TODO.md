# ECU Spec & TODO (สถานะ: เอกสารร่าง ยังไม่ได้ implement)

> เอกสารนี้บันทึกสเปกจากแพ็กเกจ Prompt 4 และข้อกำหนดล่าสุด พร้อมสถานะจริงของโค้ดในสาขา
> `arena/96630e74-esp-tools-ecu` ทุกข้อที่ระบุว่า "สมมติฐาน" ต้องยืนยันกับไฟล์ต้นฉบับและกล่องจริงก่อนใช้เขียน ECU

## 1. Checksum (สมมติฐาน — ยังไม่ยืนยัน)

| ขนาดไฟล์ | อัลกอริทึม (สมมติฐาน) | ตำแหน่ง | หมายเหตุ |
|---|---|---|---|
| 32KB, 48KB, 64KB | 16-bit Complement, Big-Endian | 2 bytes สุดท้าย | |
| 56KB, 96KB, 128KB | 32-bit Complement, Big-Endian | 4 bytes สุดท้าย | 56KB ไม่อยู่ในรายการขนาดที่รองรับของโค้ดปัจจุบัน |
| 256KB, 384KB | 32-bit Complement, Big-Endian (ค่าท้ายไฟล์) | 4 bytes สุดท้าย | อาจมีหลายโซน (Bootloader / Program / Map) |
| 512KB, Custom | ไม่กำหนด | — | วิเคราะห์เป็นตัวเลือกเท่านั้น ห้ามแก้อัตโนมัติ |

**ปัญหาที่ต้องตัดสินใจก่อน implement**
- โค้ดปัจจุบัน (`checksum.h`) **ไม่ได้เลือกอัลกอริทึมจากขนาดไฟล์** แต่ตรวจทั้ง SUM16 และ SUM32 แล้วเลือกตัวที่ผ่าน และถ้าทั้งสองผ่านจะเลือก SUM16 โดยปริยาย — ขัดกับข้อกำหนดที่ให้ "ค่าตรงทั้งสองถือว่ากำกวม"
- รายการขนาดที่รองรับปัจจุบันคือ 32/48/64/96/128/192/256/384 KB ไม่มี 56KB และ 512KB (ต้องตัดสินว่าจะเพิ่มหรือไม่)
- ไฟล์ 256KB+ อาจมีหลายโซน ค่าท้ายไฟล์ไม่พอยืนยันว่าทั้งไฟล์ถูกต้อง
- ข้อกำหนด Auto-Fix: แก้เฉพาะไฟล์ ≤128KB ที่อัลกอริทึมชัดเจน แก้ในไฟล์ชั่วคราวใน LittleFS เท่านั้น อ่านกลับและคำนวณ CRC32 ใหม่หลังแก้
- ไฟล์ที่ Checksum ไม่ผ่านต้องเก็บไว้เพื่อตรวจได้ แต่ `START_FLASH` ต้องถูกปฏิเสธทั้ง UI และเฟิร์มแวร์

**ฟิลด์ที่ข้อกำหนดระบุ (ยังไม่มีในโค้ด):** `checksumValid`, `checksumKnown`, `checksumAmbiguous`, `checksumFixed`, `checksumAlgo`, `checksumOffset`, `checksumCurrent`, `checksumExpected`, `checksumMultiBlockPossible`, `checksumAutoFixAllowed`

## 2. Recovery ECU (สถานะ: ยังไม่มีในโค้ด)

ลำดับบังคับ:
1. อัปโหลด `/upload.bin` อย่างเดียว (ไม่ส่ง START)
2. `RECOVERY_CHECK` — ตรวจขนาดกับกล่อง, CRC32, Checksum, บันทึกขนาด+CRC32 ของรอบนี้
3. Checklist ใน UI (ไฟเลี้ยงนิ่ง / ไฟล์ตรงรหัสกล่อง / สาย K-Line / ตรวจ Checksum แล้ว / ไม่แตะสาย)
4. `RECOVERY_WAKE` — LOW 70 ms, HIGH 120 ms, ฟัง RX สั้น ๆ รายงาน hex (ยังไม่ถือว่า ECU ตอบ)
5. `START_RECOVERY` — ตรวจไฟล์ซ้ำ เทียบ CRC32 กับขั้น 2 ปฏิเสธถ้าไฟล์เปลี่ยนหรือยังไม่ Wake

- สถานะส่งเป็น JSON ชนิด `recovery` และ `/api/status`: `recoveryState`, `recoveryFileReady`, `recoveryWakeSent`, `klineTransceiver`, `klineBaud`, `klineTxPin`, `klineRxPin`, `flashWriteEnabled`
- `ENABLE_ECU_FLASH_WRITE=0` หรือยังไม่มี Security Access / erase / write / verify ที่ยืนยันจาก ECU จริง → `START_RECOVERY` หยุดก่อนแตะ Flash
- `ECU_SIMULATION=1` จำลองเพื่อทดสอบ UI เท่านั้น ต้องแจ้งชัดว่าไม่ได้เขียน ECU จริง
- ข้อสังเกต: ข้อกำหนดระบุทรานซีฟเวอร์เป็น "L9627D/L9637D" ขณะที่ README ของโปรเจกต์ระบุ "L9637D / MC33290" — ต้องยืนยันรุ่นฮาร์ดแวร์

## 3. Read Flash (สถานะ: ยังไม่มีในโค้ด)

- `READ_FLASH` ผ่าน WebSocket → เมื่ออ่านเสร็จส่ง `flash_ready` → หน้าเว็บดาวน์โหลดจาก `GET /api/flash/read`
- ห้ามเสิร์ฟ `download.bin` เก่าจากรอบก่อน

## 4. HEALTH_CHECK (สถานะ: ยังไม่มีในโค้ด branch นี้)

ตารางเกณฑ์ (ตามสเปก):

| เงื่อนไข | ผล | code |
|---|---|---|
| Battery ดับเครื่อง < 11.0 V | bad | `BAT_VERY_LOW` |
| Battery ดับเครื่อง 11.0–<11.8 V | warn | `BAT_LOW` |
| Battery ติดเครื่อง < 13.0 V | warn/bad | `CHARGE_LOW` |
| Battery ติดเครื่อง > 15.0 V | bad | `CHARGE_HIGH` |
| TPS เดินเบา < 0.45 V | warn | `TPS_IDLE_LOW` |
| TPS เดินเบา > 0.55 V | warn | `TPS_IDLE_HIGH` |
| TPS ค้าง (เปลี่ยนไม่เกิน 0.02 V ขณะรอบเปลี่ยนอย่างน้อย 800 rpm) | warn | `TPS_STUCK` |
| ECT/MAP/IAT ไม่เกิน 0.05 V | bad | เช่น `MAP_SHORT_GND` |
| ECT/MAP/IAT อย่างน้อย 4.95 V | bad | เช่น `IAT_OPEN` |
| ECT/MAP/IAT ต่ำกว่า 0.2 V หรือสูงกว่า 4.8 V (ยังไม่ถึงราง) | warn | |

กติกาเพิ่มเติม: RPM ≥ 500 ถือว่าเครื่องติด, ค่าแรงดันเฉลี่ย ≤5 ตัวอย่าง (~500 ms), ค่าแตะขอบ 0.0/5.0 V แจ้งทันที, TPS ใช้ประวัติ ~5 วินาที เลือกค่าต่ำสุดตอน TPS ≤2%, มี valid flag ต่อค่า, Live Data เก่า > 1.5 s → `wait`

**ข้อควรระวัง:** เกณฑ์แรงดันของ ECT/MAP/IAT และ TPS เป็นค่าสมมติของ sensor ทั่วไป ต้องเทียบกับ ECU รุ่นเป้าหมาย

## 5. สถานะไดรเวอร์ ECU (ช่องว่างจริงในโค้ดปัจจุบัน)

ฟังก์ชันที่สเปกอ้างอิงแต่ **ไม่มีอยู่จริง** ใน `ecu_src/ESP8266_Firmware/src/main.cpp`:
`ecuPollLiveData`, `handleHealthCommand`, `handleReadDtcCommand`, `handleClearDtcCommand`, `handleReadFlashCommand`, `handleStartFlashCommand`, `handleStartRecoveryCommand`

- ไม่มี WebSocket, ไม่มี `health.html`, ไม่มี `ECU_SIMULATION` / `ENABLE_ECU_FLASH_WRITE`
- ฟังก์ชันทั้ง 7 ตัวด้านบนไม่พบในไฟล์ (ตรวจด้วย grep แล้ว)
- ฟีเจอร์ชุดนี้มีเฉพาะในไฟล์เก่า `ALL-Version/Create-Motorboy-Ai-Th-Ecu-V4-2.py` (monolithic, มี `AsyncWebSocket`, `HEALTH_CHECK`, `READ_FLASH`) ซึ่งยังไม่ได้ตรวจความถูกต้องและยังมีช่องโหว่ระดับเดียวกับที่รีวิวไว้ (H1–H4)

## 6. TODO ที่แนะนำ (ก่อนเขียนโค้ดจริง)

1. ยืนยัน Checksum: ขอไฟล์ต้นฉบับ dump ที่รู้ค่าอ่านได้จริงอย่างน้อย 1 ไฟล์ต่อขนาด และทดสอบอัลกอริทึมกับไฟล์เหล่านั้นก่อน
2. ตัดสินนิยาม "กำกวม" และกำหนดตารางขนาด→อัลกอริทึมให้ตรงกับข้อ 1 แทนการเดาจากความถูกต้องอย่างเดียว
3. ทดสอบ K-Line frame จริงของ ECU บน Bench (Init, Table, Security Access, Erase/Write/Verify) ก่อนเปิด `ENABLE_ECU_FLASH_WRITE`
4. แก้ H1–H4 จาก `CODE_REVIEW.md` ก่อนเพิ่มฟีเจอร์แฟลช
5. ยืนยันรุ่นทรานซีฟเวอร์และเกณฑ์ HEALTH_CHECK กับฮาร์ดแวร์จริง

## 7. สิ่งที่ยังไม่ได้ทำ

- แก้ความปลอดภัยการแฟลช H1–H4 ใน `ecu_src/ESP8266_Firmware/include/` (ไม่เพิ่มฟีเจอร์ใหม่): ไม่ลบเมื่อไม่รู้ขนาดแฟลช, เช็กแบตก่อนลบและระหว่างเขียน, อ่านกลับเพื่อ verify ก่อนรายงานสำเร็จ, ตรวจความจุบัฟเฟอร์ตอบกลับ
- ทดสอบด้วย host harness `tests/firmware_host/run.sh` (ผ่าน 6 กรณี กับ header ใหม่; กับ header เดิมล้มเหลวตามที่คาด)
- ยังไม่มีในโค้ด: HEALTH_CHECK ตามสเปก, Read Flash ผ่าน `/api/flash/read`, Recovery driver จริง, ECU_SIMULATION ที่ตรงสเปก, เกณฑ์ TPS/แบตตามสเปก
- เอกสารนี้ยังไม่ได้ commit
