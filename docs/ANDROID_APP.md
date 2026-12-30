# Alian ECU (`MotorBoy-Studio-Tech`) — Android App Documentation

เอกสารอ้างอิงฉบับสมบูรณ์สำหรับแอปพลิเคชัน Android (**Alian ECU** โดย **MotorBoy-Studio-Tech**) เวอร์ชัน Native Kotlin + Jetpack Compose (`versionCode 41`, `versionName 4.1.0`) สำหรับเชื่อมต่อและแฟลชกล่อง **ESP8266 K-Line ECU (DocTor S.1)**

---

## 1. ข้อมูลพื้นฐานของแอป

| รายการ | ค่า |
|---|---|
| **ชื่อแอป (`app_name`)** | `Alian ECU` |
| **ซับแบรนด์ส่วนหัว** | `MotorBoy-Studio-Tech` (ใต้เส้นขีดเน้นสี BrandRed → Cyan) |
| **Application ID** | `com.aistudio.motorboyecu.mb41kx` |
| **Namespace** | `com.motorboy.ecu` |
| **SDK** | `minSdk 26` (Android 8.0) · `compileSdk 36` · `targetSdk 36` |
| **สแต็กหลัก** | Kotlin `2.2.21`, AGP `9.1.1`, Jetpack Compose BOM `2025.05.00`, Material 3, Coil `3.1.0` |
| **ฟอนต์ในเครื่อง** | `Noto Sans Thai` (Regular/Bold), `JetBrains Mono` (Regular/Bold) |

---

## 2. โครงสร้างหน้าจอและการใช้งาน (3 แท็บหลัก)

### 2.1 แท็บโรงรถ (`GARAGE`) — `GarageScreen.kt`
1. **Live Telemetry & K-Line Heartbeat**:
   - มาตรวัดรอบเครื่องยนต์ (**RPM**) แบบตัวเลขใหญ่ พร้อมแถบเตือนเมื่อเกิน `rpmWarn`
   - กราฟคลื่นหัวใจ K-Line (`KLineHeartbeatCanvas`) แสดงความเร็วการตอบสนอง (`fast ≤ 150 ms`, `slow > 150 ms`, `silent`)
   - กริดการ์ดเซ็นเซอร์แบบปรับแต่งได้ (`TPS`, `BAT`, `ECT`, `O2`, `IGN`, `INJ`, `RTT`)
2. **แผงปรับแต่งเกจและเซ็นเซอร์ (`TelemetryCustomizeSheet`)**:
   - กดปุ่มตั้งค่าเกจบนหัวการ์ดค่าสดเพื่อเปิดแผงปรับแต่ง
   - ตั้งค่า **ขีดจำกัดเกจสูงสุด/ต่ำสุด**: `RPM Max`, `TPS Max`, `ECT Max`, `BAT Min/Max`, `O2 Max`, `INJ Max`
   - ตั้งค่า **เกณฑ์เตือน (Thresholds)**: `RPM Warn`, `ECT Warn`, `BAT Warn` และ `BAT Critical` (ใช้ร่วมกับแถบ 7dp Cue Strip และการล็อกปุ่มแฟลช)
   - เลือกเปิด/ปิดการแสดงผลแต่ละเซ็นเซอร์และรีเซ็ตเป็นค่าเริ่มต้นได้ (บันทึกถาวรในเครื่องผ่าน `CredentialStore`)
3. **5 ขั้นตอนแฟลช ECU (Sequential Beacon)**:
   - ขั้น 1: เชื่อมต่อกล่อง ECU (`connectEcu`)
   - ขั้น 2: ดูดไฟล์สำรองเดิมจาก ECU (`startDump`) และบันทึกลง `Download/MotorBoy` ผ่าน `MediaStore`
   - ขั้น 3: เลือกไฟล์ `.bin` (ขนาด `32–384 KB` ผ่าน SAF `OpenDocument` หรือโหลดตัวอย่าง Demo)
   - ขั้น 4: ตรวจและซ่อม Checksum (`SUM16` / `SUM32` complement หรือ `AUTO` ผ่าน `ChecksumEngine`)
   - ขั้น 5: ปุ่มกดค้าง **แฟลชลงกล่อง** และ **กู้ชีพ Safe-Speed Recovery** พร้อมแรงสั่นบอกระยะ 25/50/75/100% (`HapticEngine`)

### 2.2 แท็บวินิจฉัย (`DIAGNOSTICS`) — `DiagnosticsScreen.kt`
- **DTC**: อ่านรหัสข้อผิดพลาด (`CURRENT` / `STORED`) และกดค้างเพื่อล้างรหัส (`Clear DTC`)
- **Health Scan (10 วินาที)**: เก็บตัวอย่างค่าสด 10 วินาทีและประเมินสถานะแต่ละเซ็นเซอร์ (`OK`, `DEGRADED`, `FAULT`, `NO DATA`) ด้วย `HealthEvaluator`
- **Live Map Table (`/api/map`)**: แสดงตารางสูตรแปลงค่าเซ็นเซอร์ที่ตั้งค่าไว้บนกล่อง

### 2.3 แท็บกล่อง & OTA (`DEVICE`) — `DeviceScreen.kt` + `ConnectivityCard.kt`
- **สลับโหมด (`DEMO SIMULATOR` / `ESP8266 HARDWARE`)**: ทดสอบครบทุกฟังก์ชันได้โดยไม่ต้องต่อรถจริง พร้อมตัวปรับจำลอง `Heartbeat`, แบตรถ, แบตมือถือ และโหมดกลางคืน
- **ตั้งค่ากล่องครั้งแรกผ่าน USB OTG (`OtgSerialClient.kt`)**: เปิดพอร์ต serial (CH340/CP210x/FTDI/PL2303, 115200 8N1) คุยโปรโตคอล JSON หนึ่งบรรทัดต่อคำสั่ง (`otg`/`status`/`scan`/`provision`/`factory_reset`/`exit` — สเปก `PROVISIONING_OTG.md`) เพื่อรับ SSID, รหัสผ่าน Wi-Fi และ `X-MotorBoy-App` token มาเก็บเฉพาะในเครื่อง; แก้ค่า/รีเซ็ตกล่องที่ตั้งค่าแล้วต้องใช้ token ปัจจุบัน
- **ศูนย์เชื่อมต่อ (`ConnectivityStatusCard`)**: แสดงสถานะและควบคุม
  - **อินเทอร์เน็ตมือถือ (4G/5G)**: แสดงสถานะ Keep-Alive คู่กับ Wi-Fi กล่อง
  - **สิทธิ์รับ Wi-Fi กล่อง (`192.168.4.1`)**: ตรวจสิทธิ์ `NEARBY_WIFI_DEVICES` / `ACCESS_FINE_LOCATION` และปุ่มขอสิทธิ์ทันที
  - **แชร์ Wi-Fi (Hotspot)**: ปุ่มเปิด/หยุด `LocalOnlyHotspot` (แสดง SSID และรหัสผ่านเมื่อเปิด) และปุ่มเปิดหน้าตั้งค่า Hotspot ของระบบ Android
  - **USB OTG Host**: แสดงรายการอุปกรณ์ USB ที่เสียบอยู่ (เช่น `CH340/CH341`, `CP210x`, `FTDI`, `Prolific`, `Espressif`, `Arduino`, `USB Storage` พร้อม `VID:PID`), ปุ่มรีเฟรช และปุ่มขอสิทธิ์ OTG
- **Dual-OTA (`OtaManager`)**: บันทึก `MB_OTA_URL` (บังคับ `https://` เท่านั้น), โหลดอัปเดตผ่าน 4G/5G พร้อมตรวจ SHA-256 และเขียนไฟล์แบบ Atomic Staging ก่อนกดยิง OTA ลงกล่องแบบออฟไลน์

---

## 3. สถาปัตยกรรมไฟล์สำคัญ (`app/src/main/java/com/motorboy/ecu/`)

```text
com/motorboy/ecu/
├── MainActivity.kt                  # Edge-to-Edge Scaffold, Runtime Wi-Fi/SAF Launchers, Battery Receiver
├── data/
│   ├── EcuBackend.kt                # Interface สำหรับ API ของ ECU
│   ├── HardwareEcuBackend.kt        # เรียก REST API จริงของ ESP8266 (192.168.4.1)
│   └── DemoEcuBackend.kt            # ตัวจำลอง ECU ครบวงจร (Thread-safe synchronized state)
├── domain/
│   ├── ChecksumEngine.kt            # ตรวจ/ซ่อม SUM16 & SUM32 complement
│   └── HealthEvaluator.kt           # ประเมินสุขภาพเซ็นเซอร์จากการสแกน 10 วินาที
├── hardware/
│   ├── ConnectivityHub.kt           # ตรวจ 4G/5G Keep-Alive & จัดการ LocalOnlyHotspot
│   ├── UsbOtgManager.kt             # สแกนอุปกรณ์ USB OTG Host & ขอสิทธิ์ FLAG_MUTABLE
│   ├── WifiConnector.kt             # เชื่อม Wi-Fi กล่อง + per-socket routing ไม่แย่งเน็ตมือถือ
│   ├── EcuApiClient.kt              # HTTP client (ต่อตรงผ่าน EcuNetwork.network) + MediaStore save
│   ├── OtaManager.kt                # โหลด manifest/binary ผ่านเน็ตหลัก & ยิง OTA เข้ากล่อง
│   ├── CredentialStore.kt           # เก็บ creds, mode, OTA URL และ TelemetryConfig
│   └── HapticEngine.kt              # รูปแบบแรงสั่นบอกจังหวะและระยะการแฟลช
├── model/
│   └── EcuModels.kt                 # State models, TelemetryConfig, ConnectivitySummary, HotspotStatus
└── ui/
    ├── MotorBoyViewModel.kt         # StateFlow กลาง, Polling loops, OTA, OTG & Hotspot actions
    ├── theme/                       # Color.kt, Theme.kt, Type.kt
    ├── components/                  # Header, ConnectivityCard, TelemetryCards, CustomizeSheet, Flasher UI
    └── screens/                     # GarageScreen, DiagnosticsScreen, DeviceScreen
```

---

## 4. ระบบแยกท่อเครือข่ายไม่ให้เน็ตหลุด (Multi-Network Coexistence)

เพื่อป้องกันปัญหาเชื่อมต่อ Wi-Fi ของกล่อง ESP8266 (ที่ไม่มีอินเทอร์เน็ต) แล้วทำให้เน็ตมือถือ 4G/5G ในเครื่องใช้งานไม่ได้:

1. **ไม่ใช้ `bindProcessToNetwork()` แบบบังคับทั้งแอป**:
   - `WifiConnector` เก็บอ้างอิง `Network` ของกล่องไว้ที่ `EcuNetwork.network` และเปิดการเชื่อมต่อ HTTP ทุกครั้งแบบ **per-socket** ด้วย `network.openConnection(url)` เฉพาะคำสั่งที่ยิงไป `192.168.4.1`
2. **Cellular Keep-Alive (`TRANSPORT_CELLULAR`)**:
   - ขณะเชื่อม Wi-Fi ของกล่อง `WifiConnector` จะขอ NetworkRequest ที่ต้องการ `TRANSPORT_CELLULAR + NET_CAPABILITY_INTERNET` ค้างไว้เพื่อให้ Android คงลิงก์เน็ตมือถือไว้พร้อมกัน (หากระบบยอมให้เปิดคู่กันได้)
3. **OTA แยกเส้นทางเน็ตหลัก (`EcuNetwork.internetNetwork`)**:
   - `ConnectivityHub` ติดตามเครือข่ายที่มี `NET_CAPABILITY_INTERNET` และ `NET_CAPABILITY_VALIDATED` (ให้ความสำคัญกับ `TRANSPORT_CELLULAR` ก่อน และไม่เลือก `EcuNetwork.network`)
   - `OtaManager` บังคับเปิดการดาวน์โหลดผ่าน `EcuNetwork.internetNetwork` (หรือ `activeNetwork` ที่ไม่ใช่กล่อง ECU) ทำให้เช็ก/โหลดอัปเดตได้แม้ยังจับลิงก์กล่องอยู่

---

## 5. สิทธิ์ (Permissions) และความปลอดภัย

### สิทธิ์ใน `AndroidManifest.xml`
- `INTERNET`, `ACCESS_NETWORK_STATE`, `CHANGE_NETWORK_STATE` — สื่อสารกับกล่อง, ตรวจเน็ตหลัก และ Cellular Keep-Alive
- `ACCESS_WIFI_STATE`, `CHANGE_WIFI_STATE` — เชื่อมต่อ Wi-Fi กล่องและจัดการ Local Hotspot
- `NEARBY_WIFI_DEVICES` (`neverForLocation`, Android 13+) — เชื่อม Wi-Fi Specifier และเปิด Local Hotspot โดยไม่ต้องขอสิทธิ์ตำแหน่ง
- `ACCESS_FINE_LOCATION` / `ACCESS_COARSE_LOCATION` (`maxSdkVersion="32"`) — เฉพาะ Android 8–12 สำหรับการเชื่อม Wi-Fi และ Local Hotspot
- `VIBRATE` — แรงสั่นแจ้งเตือนงานแฟลช
- `<uses-feature android:name="android.hardware.wifi" android:required="false" />`
- `<uses-feature android:name="android.hardware.usb.host" android:required="false" />` — รองรับ USB OTG Host (ไม่บล็อกเครื่องที่ไม่มี OTG)

### มาตรการความปลอดภัย
- **`usesCleartextTraffic="false"`**: ปิด HTTP ทั้งหมด ยกเว้น IP `192.168.4.1` เท่านั้น (`network_security_config.xml`)
- **`allowBackup="false"`** พร้อม `data_extraction_rules.xml` และ `backup_rules.xml`: ป้องกันการสำรองข้อมูล token/รหัส Wi-Fi ขึ้นคลาวด์
- **OTA HTTPS Only**: ปฏิเสธ URL อัปเดตที่ไม่ขึ้นต้นด้วย `https://`
- **USB PendingIntent (`FLAG_MUTABLE`)**: ใช้ `Intent(ACTION_USB_PERMISSION).setPackage(ctx.packageName)` แบบ Explicit package ตามข้อกำหนด Android 14–16
- **Path Sanitization**: ล้างชื่อไฟล์จาก header/manifest เพื่อป้องกัน Path Traversal ทั้งตอน `saveFileToDownloads` และจัดเก็บไฟล์ OTA

---

## 6. คำสั่ง Build, Lint และทดสอบ

```bash
# 1. สร้าง Debug APK
./gradlew :app:assembleDebug

# 2. ตรวจสอบ Lint ทั้งโปรเจกต์
./gradlew :app:lintDebug

# 3. สร้าง Release APK (รัน lintVitalRelease และกฎ ProGuard ใน app/proguard-rules.pro)
./gradlew :app:assembleRelease
```

ไฟล์ APK ที่ได้จะอยู่ที่:
- Debug: `app/build/outputs/apk/debug/app-debug.apk`
- Release: `app/build/outputs/apk/release/app-release.apk`
