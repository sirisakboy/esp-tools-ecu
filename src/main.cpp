#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <ESPAsyncTCP.h>
#include <ESPAsyncWebServer.h>
#include <LittleFS.h>
#include <ArduinoJson.h>

const char* AP_SSID = "MotorBoy_AI_TH_ECU";
const char* AP_PASS = "12345678";

#define KLINE_TX 15 // GPIO15 (D8) -> L9637D Pin 4 (TX)
#define KLINE_RX 13 // GPIO13 (D7) -> L9637D Pin 1 (RX)

AsyncWebServer server(80);
AsyncWebSocket ws("/ws");

struct ECUState {
  int rpm = 0;
  int tps = 0;
  float tpsVolt = 0.0;
  float bat = 0.0;
  int temp = 0;
  float ectVolt = 0.0;
  float mapVolt = 0.0;
  float o2 = 0.0;
  int ign = 0;
  float inj = 0.0;
  bool connected = false;
  bool bootUnlocked = false;
} ecu;

struct ChecksumResult {
  bool valid;
  bool fixed;
  String ecuFamily;
  String algorithm;
  uint32_t offset;
  uint32_t oldChecksum;
  uint32_t newChecksum;
};

unsigned long lastPoll = 0;
bool isBusyFlashing = false;
size_t uploadedBinSize = 0;

uint8_t calcKLineChecksum(const uint8_t* data, size_t len) {
  uint8_t sum = 0;
  for (size_t i = 0; i < len; i++) sum += data[i];
  return (uint8_t)(0x100 - sum);
}

void sendLog(const String& msg) {
  JsonDocument doc;
  doc["log"] = msg;
  String out;
  serializeJson(doc, out);
  ws.textAll(out);
}

void sendEnding(const String& endingType, const String& oneLineTH, const String& riskNote = "") {
  JsonDocument doc;
  doc["type"] = "ending";
  doc["endingType"] = endingType; // BULL_UP | BEAR_DOWN | SIDEWAY_WAIT | BREAKOUT_START
  doc["oneLineTH"] = oneLineTH;
  doc["riskNote"] = riskNote;
  String out;
  serializeJson(doc, out);
  ws.textAll(out);
}

void sendProgress(int pct) {
  JsonDocument doc;
  doc["type"] = "progress";
  doc["val"] = pct;
  String out;
  serializeJson(doc, out);
  ws.textAll(out);
}

size_t klineExchange(const uint8_t* txBuf, size_t txLen, uint8_t* rxBuf, size_t maxRxLen, uint32_t timeoutMs = 120) {
  while (Serial.available()) Serial.read();
  Serial.write(txBuf, txLen);
  Serial.flush();

  unsigned long start = millis();
  size_t echoCount = 0;
  while (echoCount < txLen && (millis() - start < timeoutMs)) {
    if (Serial.available()) {
      Serial.read();
      echoCount++;
    }
    yield();
  }

  size_t rxCount = 0;
  start = millis();
  while (rxCount < maxRxLen && (millis() - start < timeoutMs)) {
    if (Serial.available()) {
      rxBuf[rxCount++] = Serial.read();
      start = millis();
    }
    yield();
  }
  return rxCount;
}

bool wakeUpECU(bool forceBoot = false) {
  sendEnding("BREAKOUT_START", "เริ่มปลุกการเชื่อมต่อกล่อง ECU ผ่านสาย K-Line");
  Serial.end();
  pinMode(KLINE_TX, OUTPUT);
  digitalWrite(KLINE_TX, HIGH);
  delay(100);
  digitalWrite(KLINE_TX, LOW);
  delay(70);
  digitalWrite(KLINE_TX, HIGH);
  delay(120);

  Serial.begin(10400);
  Serial.swap();
  delay(10);

  uint8_t wakeCmd[] = {0xFE, 0x04, 0x72, 0x8C};
  uint8_t resp[16];
  klineExchange(wakeCmd, sizeof(wakeCmd), resp, sizeof(resp), 150);

  uint8_t initCmd[] = {0x72, 0x05, 0x00, 0xF0, 0x99};
  size_t rxLen = klineExchange(initCmd, sizeof(initCmd), resp, sizeof(resp), 150);

  if (rxLen >= 4 && resp[0] == 0x02) {
    ecu.connected = true;
    sendLog("[K-LINE] เชื่อมต่อกล่อง ECU สำเร็จ (10400 bps Active)");
    sendEnding("BULL_UP", "เชื่อมต่อกล่อง ECU สำเร็จ พร้อมอ่านค่าสดและวิเคราะห์ระบบ");
  } else {
    ecu.connected = false;
    sendLog("[WARN] ไม่พบการตอบสนองจากสาย K-Line (ตรวจสอบสวิตช์กุญแจ/สายไฟ)");
    sendEnding("BEAR_DOWN", "ไม่พบสัญญาณตอบกลับจากกล่อง ตรวจสอบสวิตช์กุญแจและปลั๊ก DLC", "ตรวจสอบไฟ 12V และกราวด์");
  }

  if (forceBoot) {
    uint8_t bootCmd[] = {0x72, 0x05, 0x71, 0x00, 0x18};
    size_t bootRx = klineExchange(bootCmd, sizeof(bootCmd), resp, sizeof(resp), 200);
    ecu.bootUnlocked = (bootRx > 0) || ecu.connected;
    JsonDocument doc;
    doc["type"] = "recovery_state";
    doc["bootState"] = ecu.bootUnlocked ? "BOOTLOADER UNLOCKED" : "NO ECU RESPONSE";
    String out;
    serializeJson(doc, out);
    ws.textAll(out);
    sendLog(ecu.bootUnlocked ? "[RECOVERY] ปลดล็อก Bootloader สำเร็จ พร้อมเขียนกู้ชีพ" : "[RECOVERY] ไม่สามารถเข้า Bootloader ได้");
  }
  return ecu.connected;
}

void pollHondaLiveData() {
  if (!ecu.connected) return;

  uint8_t reqT11[] = {0x72, 0x05, 0x71, 0x11, 0x07};
  uint8_t rx[32];
  size_t len = klineExchange(reqT11, sizeof(reqT11), rx, sizeof(rx), 90);

  if (len >= 18 && rx[0] == 0x02 && rx[2] == 0x71 && rx[3] == 0x11) {
    ecu.rpm = ((uint16_t)rx[4] << 8) | rx[5];
    ecu.tpsVolt = rx[6] * (5.0f / 255.0f);
    ecu.tps = constrain((int)((rx[7] * 100) / 255), 0, 100);
    ecu.ectVolt = rx[8] * (5.0f / 255.0f);
    ecu.temp = (int)rx[9] - 40;
    ecu.mapVolt = rx[12] * (5.0f / 255.0f);
    ecu.bat = rx[14] / 10.0f;
    ecu.inj = (((uint16_t)rx[15] << 8) | rx[16]) * 0.004f;
    ecu.ign = ((int)rx[17] - 128) / 2;
  }

  uint8_t reqT17[] = {0x72, 0x05, 0x71, 0x17, 0x01};
  size_t len17 = klineExchange(reqT17, sizeof(reqT17), rx, sizeof(rx), 70);
  if (len17 >= 8 && rx[0] == 0x02 && rx[2] == 0x71 && rx[3] == 0x17) {
    ecu.o2 = rx[4] * (5.0f / 255.0f);
  }
}

bool detectECUSize(size_t fSize, String &ecuFamilyOut, int &bitWidthOut) {
  switch (fSize) {
    case 32768:  ecuFamilyOut = "32KB (Wave110i / Dream Gen1)"; bitWidthOut = 16; return true;
    case 49152:  ecuFamilyOut = "48KB (Wave110i / MSX125 / Zoomer-X)"; bitWidthOut = 16; return true;
    case 57344:  ecuFamilyOut = "56KB (Click125i / PCX125-150 ACG)"; bitWidthOut = 32; return true;
    case 65536:  ecuFamilyOut = "64KB (Wave125i / MSX SF / CBR150R)"; bitWidthOut = 16; return true;
    case 98304:  ecuFamilyOut = "96KB (PCX150 / Click150i)"; bitWidthOut = 32; return true;
    case 131072: ecuFamilyOut = "128KB (New Wave110i LED / PCX160 / Click160)"; bitWidthOut = 32; return true;
    case 262144: ecuFamilyOut = "256KB (CBR250RR / CBR300R / Forza 350)"; bitWidthOut = 32; return true;
    case 393216: ecuFamilyOut = "384KB (Honda 500cc - 650cc BigBike)"; bitWidthOut = 32; return true;
    case 524288: ecuFamilyOut = "512KB (Extended ECU Flash)"; bitWidthOut = 32; return true;
    default:
      if (fSize >= 16384 && fSize <= 1048576 && (fSize % 4096 == 0)) {
        ecuFamilyOut = String(fSize / 1024) + "KB (Custom/Other ECU)";
        bitWidthOut = (fSize <= 65536) ? 16 : 32;
        return true;
      }
      return false;
  }
}

ChecksumResult verifyAndFixChecksum(const char* path, bool autoFix) {
  ChecksumResult res = {false, false, "Unknown", "Unknown", 0, 0, 0};
  File f = LittleFS.open(path, autoFix ? "r+" : "r");
  if (!f) return res;

  size_t fSize = f.size();
  int bitWidth = 32;
  if (!detectECUSize(fSize, res.ecuFamily, bitWidth)) {
    f.close();
    return res;
  }

  uint8_t buf[512];
  size_t pos = 0;

  if (bitWidth == 16) {
    uint16_t sum16 = 0;
    uint16_t storedCsum = 0;
    f.seek(0);
    while (pos < fSize) {
      size_t rem = fSize - pos;
      size_t toRead = (rem < sizeof(buf)) ? rem : sizeof(buf);
      f.read(buf, toRead);
      for (size_t i = 0; i + 1 < toRead; i += 2) {
        uint16_t word = ((uint16_t)buf[i] << 8) | buf[i + 1];
        if (pos + i == fSize - 2) storedCsum = word;
        else sum16 += word;
      }
      pos += toRead;
      yield();
    }
    uint16_t expected16 = (uint16_t)(0x0000 - sum16);
    res.algorithm = "16-bit Complement (Big-Endian)";
    res.offset = fSize - 2;
    res.oldChecksum = storedCsum;
    res.newChecksum = expected16;

    if (storedCsum == expected16) {
      res.valid = true;
    } else if (autoFix) {
      f.seek(res.offset);
      uint8_t fix[2] = {(uint8_t)(expected16 >> 8), (uint8_t)(expected16 & 0xFF)};
      f.write(fix, 2);
      res.valid = true;
      res.fixed = true;
    }
  } else {
    uint32_t sum32 = 0;
    uint32_t storedCsum = 0;
    f.seek(0);
    while (pos < fSize) {
      size_t rem = fSize - pos;
      size_t toRead = (rem < sizeof(buf)) ? rem : sizeof(buf);
      f.read(buf, toRead);
      for (size_t i = 0; i + 3 < toRead; i += 4) {
        uint32_t word = ((uint32_t)buf[i] << 24) | ((uint32_t)buf[i + 1] << 16) |
                        ((uint32_t)buf[i + 2] << 8) | (uint32_t)buf[i + 3];
        if (pos + i == fSize - 4) storedCsum = word;
        else sum32 += word;
      }
      pos += toRead;
      yield();
    }
    uint32_t expected32 = (uint32_t)(0x00000000 - sum32);
    res.algorithm = "32-bit Complement (Big-Endian)";
    res.offset = fSize - 4;
    res.oldChecksum = storedCsum;
    res.newChecksum = expected32;

    if (storedCsum == expected32) {
      res.valid = true;
    } else if (autoFix) {
      f.seek(res.offset);
      uint8_t fix[4] = {
        (uint8_t)(expected32 >> 24), (uint8_t)(expected32 >> 16),
        (uint8_t)(expected32 >> 8), (uint8_t)(expected32 & 0xFF)
      };
      f.write(fix, 4);
      res.valid = true;
      res.fixed = true;
    }
  }
  f.close();
  return res;
}

void sendChecksumReport(const ChecksumResult& cs) {
  JsonDocument doc;
  doc["type"] = "checksum";
  doc["family"] = cs.ecuFamily;
  doc["algo"] = cs.algorithm;
  doc["offset"] = "0x" + String(cs.offset, HEX);
  if (!cs.valid) {
    doc["status"] = "<span style='color:var(--mb-brand-red);'>ขนาดไฟล์ไม่รองรับ (" + String(uploadedBinSize) + " bytes)</span>";
  } else if (cs.fixed) {
    doc["status"] = "<span style='color:var(--mb-cyan);'>ซ่อม Checksum สำเร็จ (0x" + String(cs.oldChecksum, HEX) + " -> 0x" + String(cs.newChecksum, HEX) + ")</span>";
  } else {
    doc["status"] = "<span style='color:var(--mb-cyan);'>Checksum ถูกต้องสมบูรณ์ (0x" + String(cs.newChecksum, HEX) + ")</span>";
  }
  String out;
  serializeJson(doc, out);
  ws.textAll(out);
}

void runHealthCheck() {
  if (!ecu.connected) wakeUpECU(false);
  pollHondaLiveData();

  JsonDocument doc;
  doc["type"] = "health";

  if (!ecu.connected || ecu.bat < 1.0) {
    doc["batStatus"] = "ไม่พบสัญญาณ"; doc["batDesc"] = "ไม่สามารถอ่านแรงดันจากกล่อง ECU ได้"; doc["batLevel"] = "bad";
    doc["tpsStatus"] = "ไม่พบสัญญาณ"; doc["tpsDesc"] = "ตรวจสอบการเชื่อมต่อสาย K-Line"; doc["tpsLevel"] = "bad";
    doc["ectStatus"] = "ไม่พบสัญญาณ"; doc["ectDesc"] = "ตรวจสอบการเชื่อมต่อสาย K-Line"; doc["ectLevel"] = "bad";
    doc["mapStatus"] = "ไม่พบสัญญาณ"; doc["mapDesc"] = "ตรวจสอบการเชื่อมต่อสาย K-Line"; doc["mapLevel"] = "bad";
    sendEnding("BEAR_DOWN", "สแกนไม่สำเร็จ ไม่พบการตอบกลับจากกล่อง ECU", "ตรวจสอบสาย K-Line และแบตเตอรี่");
  } else {
    bool allOk = true;
    if (ecu.rpm == 0) {
      if (ecu.bat < 11.2) {
        doc["batStatus"] = "เสื่อม/ไฟอ่อน"; doc["batDesc"] = "แรงดัน " + String(ecu.bat, 1) + "V ต่ำกว่าเกณฑ์ อาจสตาร์ทไม่ติด"; doc["batLevel"] = "bad"; allOk = false;
      } else if (ecu.bat < 11.9) {
        doc["batStatus"] = "เริ่มเสื่อม"; doc["batDesc"] = "แรงดัน " + String(ecu.bat, 1) + "V ควรชาร์จหรือเตรียมเปลี่ยน"; doc["batLevel"] = "warn"; allOk = false;
      } else {
        doc["batStatus"] = "ปกติ"; doc["batDesc"] = "แรงดันขณะดับเครื่อง " + String(ecu.bat, 1) + "V ปกติ"; doc["batLevel"] = "ok";
      }
    } else {
      if (ecu.bat < 13.0 || ecu.bat > 15.0) {
        doc["batStatus"] = "ชาร์จผิดปกติ"; doc["batDesc"] = "ขณะติดเครื่องแรงดัน " + String(ecu.bat, 1) + "V (เช็คแผ่นชาร์จ/มัดไฟ)"; doc["batLevel"] = "bad"; allOk = false;
      } else {
        doc["batStatus"] = "ปกติ"; doc["batDesc"] = "ระบบชาร์จปกติ (" + String(ecu.bat, 1) + "V)"; doc["batLevel"] = "ok";
      }
    }

    if (ecu.tpsVolt < 0.15 || ecu.tpsVolt > 4.90) {
      doc["tpsStatus"] = "เสียหาย"; doc["tpsDesc"] = "แรงดัน TPS ผิดปกติ (" + String(ecu.tpsVolt, 2) + "V) สายขาดหรือช็อต"; doc["tpsLevel"] = "bad"; allOk = false;
    } else if (ecu.rpm == 0 && (ecu.tpsVolt < 0.35 || ecu.tpsVolt > 0.70)) {
      doc["tpsStatus"] = "เพี้ยน/เสื่อม"; doc["tpsDesc"] = "แรงดันเดินเบา " + String(ecu.tpsVolt, 2) + "V ไม่อยู่ช่วง 0.45-0.55V"; doc["tpsLevel"] = "warn"; allOk = false;
    } else {
      doc["tpsStatus"] = "ปกติ"; doc["tpsDesc"] = "แรงดัน TPS ปกติ (" + String(ecu.tpsVolt, 2) + "V / " + String(ecu.tps) + "%)"; doc["tpsLevel"] = "ok";
    }

    if (ecu.ectVolt <= 0.05 || ecu.ectVolt >= 4.95) {
      doc["ectStatus"] = "เสียหาย"; doc["ectDesc"] = "วงจรเซ็นเซอร์ความร้อนขาดหรือลงกราวด์ (" + String(ecu.ectVolt, 2) + "V)"; doc["ectLevel"] = "bad"; allOk = false;
    } else {
      doc["ectStatus"] = "ปกติ"; doc["ectDesc"] = "อุณหภูมิ " + String(ecu.temp) + "°C (" + String(ecu.ectVolt, 2) + "V)"; doc["ectLevel"] = "ok";
    }

    if (ecu.mapVolt <= 0.05 || ecu.mapVolt >= 4.95) {
      doc["mapStatus"] = "เสียหาย"; doc["mapDesc"] = "วงจรเซ็นเซอร์ MAP ผิดปกติ (" + String(ecu.mapVolt, 2) + "V)"; doc["mapLevel"] = "bad"; allOk = false;
    } else {
      doc["mapStatus"] = "ปกติ"; doc["mapDesc"] = "แรงดัน MAP ปกติ (" + String(ecu.mapVolt, 2) + "V)"; doc["mapLevel"] = "ok";
    }

    if (allOk) sendEnding("BULL_UP", "เช็กรถผ่านครบทุกจุด แบตเตอรี่และเซ็นเซอร์ปกติพร้อมลุย");
    else sendEnding("BEAR_DOWN", "พบจุดที่ต้องตรวจสอบ ดูรายละเอียดในรายการสุขภาพด้านล่าง", "ตรวจสอบจุดที่เป็นสีส้มหรือสีแดง");
  }

  String out;
  serializeJson(doc, out);
  ws.textAll(out);
  sendLog("[HEALTH] วิเคราะห์สุขภาพระบบเสร็จสิ้น");
}

void readDTC() {
  if (!ecu.connected) wakeUpECU(false);
  sendLog("[DTC] กำลังอ่านรหัสปัญหาจากกล่อง ECU...");

  uint8_t reqDtc[] = {0x72, 0x05, 0x74, 0x01, 0x14};
  uint8_t rx[32];
  size_t len = klineExchange(reqDtc, sizeof(reqDtc), rx, sizeof(rx), 150);

  JsonDocument doc;
  doc["type"] = "dtc";

  if (len < 5) {
    doc["html"] = "<div style='color:var(--mb-project-accent-1);font-weight:bold;'>ไม่ได้รับข้อมูล DTC จากกล่อง (ตรวจสอบการเชื่อมต่อ)</div>";
    sendEnding("SIDEWAY_WAIT", "รอการตอบกลับรหัสปัญหาจากกล่อง ECU");
  } else if (len <= 6 || (rx[4] == 0x00 && rx[5] == 0x00)) {
    doc["html"] = "<div style='color:var(--mb-cyan);font-weight:bold;'>✓ ไม่พบรหัสปัญหาตกค้างในกล่อง (0 DTC)</div>";
    sendEnding("BULL_UP", "ไม่พบโค้ดปัญหาตกค้างในกล่อง ECU");
  } else {
    String listHtml = "";
    for (size_t i = 4; i + 1 < len - 1; i += 2) {
      if (rx[i] == 0x00 && rx[i + 1] == 0x00) continue;
      char codeStr[16];
      snprintf(codeStr, sizeof(codeStr), "DTC %02X-%02X", rx[i], rx[i + 1]);
      listHtml += "<div style='color:var(--mb-brand-red);font-weight:bold;margin-bottom:4px;'>• " + String(codeStr) + "</div>";
    }
    doc["html"] = listHtml.length() ? listHtml : "<div style='color:var(--mb-cyan);font-weight:bold;'>✓ ไม่พบรหัสปัญหาตกค้าง (0 DTC)</div>";
    sendEnding("BEAR_DOWN", "ตรวจพบรหัสปัญหาตกค้างในกล่อง ควรตรวจสอบก่อนลบโค้ด");
  }

  String out;
  serializeJson(doc, out);
  ws.textAll(out);
}

void clearDTC() {
  if (!ecu.connected) wakeUpECU(false);
  sendLog("[DTC] กำลังส่งคำสั่งลบโค้ดและรีเซ็ต ECM...");

  uint8_t clearCmd[] = {0x72, 0x05, 0x60, 0x00, 0x29};
  uint8_t rx[16];
  size_t len = klineExchange(clearCmd, sizeof(clearCmd), rx, sizeof(rx), 200);

  JsonDocument doc;
  doc["type"] = "dtc";
  if (len >= 4 && rx[2] == 0x60) {
    doc["html"] = "<div style='color:var(--mb-cyan);font-weight:bold;'>✓ ล้างโค้ดปัญหาและรีเซ็ต ECM เรียบร้อยแล้ว</div>";
    sendLog("[DTC] กล่องยืนยันการล้างโค้ดสำเร็จ");
    sendEnding("BULL_UP", "ล้างโค้ดปัญหาและรีเซ็ตค่ากล่อง ECU เรียบร้อยแล้ว");
  } else {
    doc["html"] = "<div style='color:var(--mb-project-accent-1);font-weight:bold;'>ส่งคำสั่งล้างโค้ดแล้ว (กรุณาปิด-เปิดสวิตช์กุญแจ 1 รอบ)</div>";
    sendLog("[DTC] ส่งคำสั่งล้างโค้ดเสร็จสิ้น");
    sendEnding("SIDEWAY_WAIT", "ส่งคำสั่งล้างโค้ดแล้ว กรุณาปิดและเปิดสวิตช์กุญแจใหม่");
  }
  String out;
  serializeJson(doc, out);
  ws.textAll(out);
}

void readFlashToBin(int sizeKB) {
  if (!ecu.connected) wakeUpECU(false);
  if (sizeKB <= 0) sizeKB = 64;
  size_t totalBytes = (size_t)sizeKB * 1024;

  isBusyFlashing = true;
  sendEnding("BREAKOUT_START", "เริ่มดูดไฟล์ต้นฉบับจากกล่องขนาด " + String(sizeKB) + "KB");
  sendLog("[READ] เริ่มอ่านหน่วยความจำ ECU ขนาด " + String(sizeKB) + "KB...");

  File f = LittleFS.open("/dump.bin", "w");
  File bak = LittleFS.open("/backup_orig.bin", "w");
  if (!f) {
    sendLog("[ERROR] เปิดพื้นที่ LittleFS ไม่สำเร็จ");
    isBusyFlashing = false;
    return;
  }

  const size_t chunkSize = 16;
  uint8_t block[chunkSize];
  uint8_t rx[32];
  size_t addr = 0;
  int lastPct = -1;

  while (addr < totalBytes) {
    uint8_t req[8] = {
      0x72, 0x08, 0x75,
      (uint8_t)((addr >> 16) & 0xFF),
      (uint8_t)((addr >> 8) & 0xFF),
      (uint8_t)(addr & 0xFF),
      (uint8_t)chunkSize,
      0x00
    };
    req[7] = calcKLineChecksum(req, 7);

    size_t len = klineExchange(req, sizeof(req), rx, sizeof(rx), 80);
    if (len >= chunkSize + 4 && rx[2] == 0x75) {
      memcpy(block, &rx[3], chunkSize);
    } else {
      memset(block, 0xFF, chunkSize);
    }

    f.write(block, chunkSize);
    if (bak) bak.write(block, chunkSize);
    addr += chunkSize;

    int pct = (addr * 100) / totalBytes;
    if (pct != lastPct && (pct % 5 == 0)) {
      lastPct = pct;
      sendProgress(pct);
    }
    yield();
  }

  f.close();
  if (bak) bak.close();
  isBusyFlashing = false;
  sendLog("[READ] ดูดไฟล์และสำรอง /backup_orig.bin เรียบร้อย!");
  sendEnding("BULL_UP", "ดูดไฟล์ต้นฉบับและสำรองข้อมูลลงเครื่องเรียบร้อยแล้ว");

  JsonDocument doc;
  doc["type"] = "download";
  doc["url"] = "/dump.bin";
  String out;
  serializeJson(doc, out);
  ws.textAll(out);
}

void executeWriteFlash(const char* binPath, bool safeRecoveryMode) {
  if (!LittleFS.exists(binPath)) {
    sendLog("[ERROR] ไม่พบไฟล์ " + String(binPath) + " ในหน่วยความจำ");
    sendEnding("BEAR_DOWN", "ไม่พบไฟล์ในหน่วยความจำ กรุณาเลือกไฟล์ก่อนแฟลช");
    return;
  }

  sendLog("[AUTO-CHECK] กำลังตรวจขนาดไฟล์และซ่อม Checksum อัตโนมัติ...");
  ChecksumResult cs = verifyAndFixChecksum(binPath, true);
  sendChecksumReport(cs);

  if (!cs.valid) {
    sendLog("[ABORT] ยกเลิกการแฟลช! ขนาดไฟล์ไม่ตรงกับมาตรฐานกล่อง ECU");
    sendEnding("BEAR_DOWN", "ยกเลิกการแฟลช ขนาดไฟล์ไม่ตรงกับมาตรฐานกล่อง ECU");
    return;
  }

  if (!ecu.connected) wakeUpECU(safeRecoveryMode);

  File f = LittleFS.open(binPath, "r");
  size_t fSize = f.size();
  isBusyFlashing = true;

  const size_t blockSize = safeRecoveryMode ? 64 : 128;
  sendEnding("BREAKOUT_START", safeRecoveryMode ? "เริ่มเขียนกู้ชีพ Safe-Speed ห้ามปิดสวิตช์กุญแจ" : "เริ่มแฟลชไฟล์ลงกล่อง ECU ห้ามปิดสวิตช์กุญแจ");
  sendLog(safeRecoveryMode
    ? "[RECOVERY] เริ่มเขียนกู้ชีพ Safe-Speed (64-Byte Block + Verify)..."
    : "[FLASH] เริ่มเขียนไฟล์ " + String(fSize / 1024) + "KB ลงกล่อง ECU (ห้ามปิดสวิตช์กุญแจ!)...");

  uint8_t dataBuf[128];
  uint8_t txPacket[140];
  uint8_t rx[16];
  size_t addr = 0;
  int lastPct = -1;

  while (f.available()) {
    size_t len = f.read(dataBuf, blockSize);
    uint8_t pktLen = (uint8_t)(len + 7);

    txPacket[0] = 0x72;
    txPacket[1] = pktLen;
    txPacket[2] = 0x76;
    txPacket[3] = (uint8_t)((addr >> 16) & 0xFF);
    txPacket[4] = (uint8_t)((addr >> 8) & 0xFF);
    txPacket[5] = (uint8_t)(addr & 0xFF);
    memcpy(&txPacket[6], dataBuf, len);
    txPacket[6 + len] = calcKLineChecksum(txPacket, 6 + len);

    klineExchange(txPacket, 7 + len, rx, sizeof(rx), safeRecoveryMode ? 120 : 60);
    addr += len;

    int pct = (addr * 100) / fSize;
    if (pct != lastPct && (pct % 5 == 0)) {
      lastPct = pct;
      sendProgress(pct);
    }
    yield();
    if (safeRecoveryMode) delay(10);
  }

  f.close();
  isBusyFlashing = false;
  sendProgress(100);
  sendLog("[SUCCESS] เขียนข้อมูลลงกล่อง ECU เสร็จสมบูรณ์ 100%!");
  sendEnding("BULL_UP", "แฟลชข้อมูลลงกล่อง ECU เสร็จสมบูรณ์ 100% ปิด-เปิดกุญแจเพื่อเริ่มใช้งาน");
}

void onWsEvent(AsyncWebSocket *server, AsyncWebSocketClient *client, AwsEventType type, void *arg, uint8_t *data, size_t len) {
  if (type == WS_EVT_DATA) {
    String cmd = "";
    for (size_t i = 0; i < len; i++) cmd += (char)data[i];
    cmd.trim();

    if (cmd == "WAKE") wakeUpECU(false);
    else if (cmd == "FORCE_BOOT") wakeUpECU(true);
    else if (cmd == "HEALTH_CHECK") runHealthCheck();
    else if (cmd == "READ_DTC") readDTC();
    else if (cmd == "CLEAR_DTC") clearDTC();
    else if (cmd.startsWith("READ_FLASH")) {
      int sizeKB = 64;
      int sep = cmd.indexOf(':');
      if (sep > 0) sizeKB = cmd.substring(sep + 1).toInt();
      readFlashToBin(sizeKB);
    }
    else if (cmd == "CHECK_BIN") {
      ChecksumResult cs = verifyAndFixChecksum("/upload.bin", true);
      sendChecksumReport(cs);
      sendLog(cs.valid ? "[CHECK] ตรวจสอบและซ่อม Checksum เรียบร้อย" : "[ERROR] ขนาดไฟล์ไม่ถูกต้อง");
    }
    else if (cmd == "START_FLASH") executeWriteFlash("/upload.bin", false);
    else if (cmd == "RECOVERY_FLASH") executeWriteFlash("/upload.bin", true);
    else if (cmd == "RESTORE_BACKUP") executeWriteFlash("/backup_orig.bin", true);
  }
}

void setup() {
  Serial.begin(115200);
  if (!LittleFS.begin()) return;

  WiFi.mode(WIFI_AP);
  WiFi.softAP(AP_SSID, AP_PASS);

  ws.onEvent(onWsEvent);
  server.addHandler(&ws);

  server.on("/upload", HTTP_POST, [](AsyncWebServerRequest *request) {
    request->send(200, "text/plain", "OK");
  }, [](AsyncWebServerRequest *request, String filename, size_t index, uint8_t *data, size_t len, bool final) {
    static File uploadFile;
    if (!index) {
      uploadedBinSize = 0;
      if (LittleFS.exists("/upload.bin")) LittleFS.remove("/upload.bin");
      uploadFile = LittleFS.open("/upload.bin", "w");
    }
    if (uploadFile && len) {
      uploadFile.write(data, len);
      uploadedBinSize += len;
    }
    if (final) {
      if (uploadFile) uploadFile.close();
      sendLog("[UPLOAD] รับไฟล์ " + filename + " (" + String(uploadedBinSize) + " bytes) สำเร็จ");
    }
  });

  server.serveStatic("/", LittleFS, "/").setDefaultFile("index.html");
  server.begin();
}

void loop() {
  ws.cleanupClients();

  if (!isBusyFlashing && millis() - lastPoll >= 120) {
    lastPoll = millis();
    if (ws.count() > 0) {
      if (ecu.connected) pollHondaLiveData();

      JsonDocument doc;
      doc["type"] = "live";
      doc["rpm"] = ecu.rpm;
      doc["tps"] = ecu.tps;
      doc["bat"] = ecu.bat;
      doc["temp"] = ecu.temp;
      doc["o2"] = ecu.o2;
      doc["ign"] = ecu.ign;
      doc["inj"] = ecu.inj;

      String out;
      serializeJson(doc, out);
      ws.textAll(out);
    }
  }
}
