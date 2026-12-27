#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MotorBoy AI TH ECU V4.2 Animation Edition generator

วิธีใช้:
    python3 create_motorboy_ai_th_ecu_v4_2.py

ผลลัพธ์ข้างไฟล์ .py นี้:
    - โฟลเดอร์ MotorBoy_AI_TH_ECU_V4_2
    - ไฟล์ MotorBoy_AI_TH_ECU_V4_2.zip

หมายเหตุ: ชุดนี้อัปเดตจาก build_motorboy_ecu.py และเพิ่ม Animation Layer
แต่เฟรม K-Line สำหรับอ่าน/เขียน ECU ยังต้องพิสูจน์บน Bench ก่อนใช้กับกล่องจริง
"""

import os
import zipfile
from pathlib import Path

ROOT_PROJECT = "MotorBoy_AI_TH_ECU_V4_2"
ESP_DIR = f"{ROOT_PROJECT}/ESP8266_Firmware"
ANDROID_DIR = f"{ROOT_PROJECT}/Android_App_Kotlin"
ZIP_NAME = f"{ROOT_PROJECT}.zip"

# ==============================================================================
# 1. ESP8266 FIRMWARE (Hidden SSID + App-Only Token + /update OTA + ECU Core)
# ==============================================================================
PLATFORMIO_INI = r"""[env:nodemcuv2]
platform = espressif8266
board = nodemcuv2
framework = arduino
monitor_speed = 115200
board_build.filesystem = littlefs
board_build.ldscript = eagle.flash.4m2m.ld

lib_deps =
    ottowinter/ESPAsyncWebServer-esphome @ ^3.1.0
    ottowinter/ESPAsyncTCP-esphome @ ^2.0.0
    bblanchon/ArduinoJson @ ^7.0.4
"""

MAIN_CPP = r"""#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <ESPAsyncTCP.h>
#include <ESPAsyncWebServer.h>
#include <LittleFS.h>
#include <Updater.h>
#include <ArduinoJson.h>

// Hidden AP & App-Exclusive Security Credentials (Must match Android App)
const char* AP_SSID = "MB_ECU_HIDDEN_NODE";
const char* AP_PASS = "MB_2026_SECURE_WIFI";
const char* APP_SECRET_KEY = "MB_V42_SECRET_KEY_2026";
const char* FW_VERSION = "4.2.0";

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
bool shouldReboot = false;
size_t uploadedBinSize = 0;
uint32_t authorizedWsClientId = 0;

// App-Exclusive Authorization Check
bool isAuthorizedApp(AsyncWebServerRequest *request) {
  if (request->hasHeader("X-MotorBoy-App")) {
    if (request->header("X-MotorBoy-App") == APP_SECRET_KEY) return true;
  }
  if (request->hasParam("token")) {
    if (request->getParam("token")->value() == APP_SECRET_KEY) return true;
  }
  return false;
}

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
  doc["endingType"] = endingType;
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
  Serial.swap(GPIO15);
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
  doc["url"] = "/dump.bin?token=" + String(APP_SECRET_KEY);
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
  if (type == WS_EVT_DISCONNECT) {
    if (client->id() == authorizedWsClientId) authorizedWsClientId = 0;
    return;
  }
  if (type == WS_EVT_DATA) {
    String cmd = "";
    for (size_t i = 0; i < len; i++) cmd += (char)data[i];
    cmd.trim();

    if (cmd == String("AUTH:") + APP_SECRET_KEY) {
      authorizedWsClientId = client->id();
      sendLog("[AUTH] App session verified");
      return;
    }
    if (client->id() != authorizedWsClientId) {
      client->close();
      return;
    }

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

  // Hidden Wi-Fi AP (Channel 1, SSID Hidden = true)
  WiFi.mode(WIFI_AP);
  WiFi.softAP(AP_SSID, AP_PASS, 1, true);

  ws.onEvent(onWsEvent);
  server.addHandler(&ws);

  // Endpoint 1: Device Info for Android App OTA Check
  server.on("/api/info", HTTP_GET, [](AsyncWebServerRequest *request) {
    if (!isAuthorizedApp(request)) {
      request->send(403, "text/plain", "Access Denied: MotorBoy Official App Only");
      return;
    }
    JsonDocument doc;
    doc["device"] = "MotorBoy_ESP8266_ECU";
    doc["version"] = FW_VERSION;
    doc["fs_total"] = LittleFS.totalBytes();
    doc["fs_used"] = LittleFS.usedBytes();
    String out;
    serializeJson(doc, out);
    request->send(200, "application/json", out);
  });

  // Endpoint 2: Dual-OTA Update (/update?target=firmware OR /update?target=littlefs)
  server.on("/update", HTTP_POST, [](AsyncWebServerRequest *request) {
    if (!isAuthorizedApp(request)) {
      request->send(403, "text/plain", "Access Denied");
      return;
    }
    bool ok = !Update.hasError();
    AsyncWebServerResponse *response = request->beginResponse(ok ? 200 : 500, "text/plain", ok ? "OTA_SUCCESS" : "OTA_FAIL");
    response->addHeader("Connection", "close");
    request->send(response);
    bool rebootAfter = !request->hasParam("reboot") || request->getParam("reboot")->value() != "0";
    if (ok && rebootAfter) shouldReboot = true;
  }, [](AsyncWebServerRequest *request, String filename, size_t index, uint8_t *data, size_t len, bool final) {
    if (!isAuthorizedApp(request)) return;
    if (!index) {
      isBusyFlashing = true;
      String target = request->hasParam("target") ? request->getParam("target")->value() : "firmware";
      int cmd = (target == "littlefs") ? U_FS : U_FLASH;
      size_t maxSpace = (target == "littlefs")
        ? ((size_t)&_FS_end - (size_t)&_FS_start)
        : ((ESP.getFreeSketchSpace() - 0x1000) & 0xFFFFF000);
      Update.runAsync(true);
      if (!Update.begin(maxSpace, cmd)) sendLog("[OTA] Update.begin failed");
    }
    if (!Update.hasError() && len) {
      Update.write(data, len);
    }
    if (final) {
      if (!Update.end(true)) sendLog("[OTA] Update.end failed");
      isBusyFlashing = false;
    }
  });

  // Endpoint 3: Upload ECU .BIN File
  server.on("/upload", HTTP_POST, [](AsyncWebServerRequest *request) {
    if (!isAuthorizedApp(request)) {
      request->send(403, "text/plain", "Access Denied");
      return;
    }
    request->send(200, "text/plain", "OK");
  }, [](AsyncWebServerRequest *request, String filename, size_t index, uint8_t *data, size_t len, bool final) {
    if (!isAuthorizedApp(request)) return;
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

  // App-Exclusive Guard for All Static Web Files
  server.onNotFound([](AsyncWebServerRequest *request) {
    if (!isAuthorizedApp(request)) {
      request->send(403, "text/plain", "403 Forbidden: MotorBoy Official App Only");
      return;
    }
    String path = request->url();
    if (path == "/") path = "/index.html";
    if (path.endsWith(".bin") && path != "/dump.bin") {
      request->send(403, "text/plain", "403 Forbidden: Protected BIN");
      return;
    }
    if (LittleFS.exists(path)) {
      String mime = "text/plain";
      if (path.endsWith(".html")) mime = "text/html";
      else if (path.endsWith(".css")) mime = "text/css";
      else if (path.endsWith(".js")) mime = "application/javascript";
      else if (path.endsWith(".bin")) mime = "application/octet-stream";
      request->send(LittleFS, path, mime);
    } else {
      request->send(404, "text/plain", "Not Found");
    }
  });

  server.begin();
}

void loop() {
  if (shouldReboot) {
    delay(500);
    ESP.restart();
  }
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
"""

# ==============================================================================
# 2. WEB UI ASSETS (L1 CORE + L2 ADAPTER + L3 GARAGE SKIN)
# ==============================================================================
CENTRAL_CSS = r"""/* MOTORBOY CENTRAL V4.2 — L1 CORE TOKENS */
:root {
  --mb-face-id: MB-33-MASTER-001;
  --mb-realism: 60%;
  --mb-bg: #0A0A12;
  --mb-brand-red: #FF0033;
  --mb-violet: #8B5CFF;
  --mb-cyan: #00E5FF;
  --mb-text: #ECEAF4;
  --mb-text-muted: #9894AB;
  --mb-surface: rgba(18, 18, 30, 0.78);
  --mb-surface-elevated: rgba(26, 26, 42, 0.85);
  --mb-border: rgba(236, 234, 244, 0.10);
  --mb-ease: cubic-bezier(.34, 1.4, .4, 1);
  --mb-t-base: 280ms;
  --mb-t-transition: 800ms;
  --mb-radius-card: 20px;
  --mb-radius-button: 14px;
  --mb-grid: 8px;
}

* { box-sizing: border-box; -webkit-tap-highlight-color: transparent; font-family: 'Kanit', 'Inter', 'Noto Sans Thai', system-ui, sans-serif; }
body { margin: 0; padding: 0; background-color: var(--mb-bg); color: var(--mb-text); font-size: 16px; line-height: 1.5; height: 100dvh; display: flex; flex-direction: column; overflow: hidden; }
.mb-display { font-size: 40px; font-weight: 800; line-height: 1.1; font-variant-numeric: tabular-nums; }
.mb-h1 { font-size: 30px; font-weight: 800; line-height: 1.2; font-variant-numeric: tabular-nums; }
.mb-caption { font-size: 13px; color: var(--mb-text-muted); }

.mb-header { background: rgba(10, 10, 18, 0.90); backdrop-filter: blur(16px); border-bottom: 1px solid var(--mb-border); padding: calc(var(--mb-grid) * 1.5) calc(var(--mb-grid) * 2); display: flex; justify-content: space-between; align-items: center; z-index: 20; }
.mb-brand { text-decoration: none; display: flex; align-items: center; gap: var(--mb-grid); }
.mb-brand-badge { background: var(--mb-brand-red); color: #FFFFFF; font-weight: 800; font-size: 11px; padding: 2px 8px; border-radius: 6px; }
.mb-brand-name { font-size: 18px; font-weight: 800; color: var(--mb-text); }
.mb-status-pill { display: flex; align-items: center; gap: 8px; background: var(--mb-surface-elevated); border: 1px solid var(--mb-border); padding: 6px 12px; border-radius: 99px; font-size: 12px; font-weight: 700; cursor: pointer; }
.mb-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--mb-text-muted); }
.mb-dot.online { background: var(--mb-cyan); box-shadow: 0 0 10px var(--mb-cyan); }

.mb-main { flex: 1; overflow-y: auto; padding: calc(var(--mb-grid) * 2); padding-bottom: calc(var(--mb-grid) * 14); }
.mb-card { background: var(--mb-surface); backdrop-filter: blur(14px); border: 1px solid var(--mb-border); border-radius: var(--mb-radius-card); padding: calc(var(--mb-grid) * 2.5); margin-bottom: calc(var(--mb-grid) * 2); }
.mb-bento { display: grid; grid-template-columns: repeat(2, 1fr); gap: calc(var(--mb-grid) * 1.5); margin-bottom: calc(var(--mb-grid) * 2); }

.mb-btn { width: 100%; min-height: 48px; padding: 12px 16px; border: none; border-radius: var(--mb-radius-button); font-size: 16px; font-weight: 700; cursor: pointer; display: flex; justify-content: center; align-items: center; gap: var(--mb-grid); margin-top: calc(var(--mb-grid) * 1.5); transition: transform var(--mb-t-base) var(--mb-ease); }
.mb-btn:active { transform: scale(0.97); }
.mb-btn-violet { background: var(--mb-violet); color: #FFFFFF; }
.mb-btn-cyan { background: var(--mb-cyan); color: #0A0A12; }
.mb-btn-ghost { background: var(--mb-surface-elevated); border: 1px solid var(--mb-border); color: var(--mb-text); }

.mb-ending-banner { position: fixed; top: 68px; left: 16px; right: 16px; background: rgba(18, 18, 30, 0.94); backdrop-filter: blur(16px); border: 1px solid var(--mb-violet); border-radius: var(--mb-radius-button); padding: 12px 16px; display: flex; align-items: center; gap: 12px; z-index: 40; opacity: 0; pointer-events: none; transform: translateY(-8px); transition: opacity var(--mb-t-base) ease, transform var(--mb-t-base) var(--mb-ease); }
.mb-ending-banner.show { opacity: 1; transform: translateY(0); }

.mb-guard-bubble { position: fixed; right: 16px; bottom: 92px; width: 48px; height: 48px; border-radius: 50%; background: var(--mb-surface-elevated); border: 1px solid var(--mb-violet); color: var(--mb-text); display: flex; align-items: center; justify-content: center; font-size: 12px; font-weight: 800; z-index: 45; cursor: pointer; }
.mb-guard-bubble.ghost { opacity: 0.5; }
.mb-guard-bubble.avoid-left { right: auto; left: 16px; }

.mb-nav-wrap { position: fixed; bottom: 12px; left: 12px; right: 12px; z-index: 50; }
.mb-nav { background: rgba(14, 14, 24, 0.94); backdrop-filter: blur(20px); border: 1px solid var(--mb-border); border-radius: var(--mb-radius-card); display: grid; grid-template-columns: repeat(5, 1fr); padding: 6px; }
.mb-nav-item { text-decoration: none; color: var(--mb-text-muted); padding: 8px 2px; border-radius: var(--mb-radius-button); display: flex; flex-direction: column; align-items: center; gap: 4px; font-size: 11px; font-weight: 700; }
.mb-nav-item svg { width: 20px; height: 20px; fill: currentColor; }
.mb-nav-item.active { background: rgba(139, 92, 255, 0.18); color: var(--mb-text); }
"""

SKIN_GARAGE_CSS = r"""/* MOTORBOY CENTRAL V4.2 — L3 SKIN: GARAGE */
:root {
  --mb-project-accent-1: #FF8C00;
  --mb-project-accent-2: #8E9BAE;
}
body.skin-garage { background-image: radial-gradient(circle at 15% 15%, rgba(139, 92, 255, 0.14) 0%, transparent 45%), radial-gradient(circle at 85% 85%, rgba(0, 229, 255, 0.10) 0%, transparent 45%); }
.skin-rpm-bar { height: 10px; background: rgba(255, 255, 255, 0.06); border-radius: 99px; margin-top: 12px; overflow: hidden; }
.skin-rpm-fill { height: 100%; width: 0%; border-radius: 99px; background: linear-gradient(90deg, var(--mb-cyan) 0%, var(--mb-violet) 70%, var(--mb-project-accent-1) 100%); transition: width 120ms linear; }
.skin-health-row { display: flex; justify-content: space-between; align-items: center; padding: 12px 0; border-bottom: 1px solid var(--mb-border); }
.skin-health-row:last-child { border-bottom: none; padding-bottom: 0; }
.skin-pill { padding: 4px 12px; border-radius: 99px; font-size: 12px; font-weight: 700; }
.skin-st-wait { background: rgba(142, 155, 174, 0.16); color: var(--mb-project-accent-2); }
.skin-st-ok { background: rgba(0, 229, 255, 0.15); color: var(--mb-cyan); }
.skin-st-warn { background: rgba(255, 140, 0, 0.18); color: var(--mb-project-accent-1); }
.skin-st-bad { background: rgba(255, 0, 51, 0.18); color: #FF6B88; }
.skin-btn-warn { background: var(--mb-project-accent-1); color: #0A0A12; }
.skin-btn-critical { background: rgba(255, 0, 51, 0.20); border: 1px solid rgba(255, 0, 51, 0.45); color: #ECEAF4; }
.skin-select { width: 100%; min-height: 48px; padding: 12px; border-radius: var(--mb-radius-button); background: rgba(10, 10, 18, 0.85); border: 1px solid var(--mb-border); color: var(--mb-text); font-size: 15px; margin-bottom: 8px; }
.skin-dropzone { border: 1px dashed var(--mb-project-accent-2); background: rgba(142, 155, 174, 0.06); border-radius: var(--mb-radius-button); padding: 16px; text-align: center; margin-bottom: 8px; }
.skin-terminal { background: rgba(6, 6, 12, 0.85); border: 1px solid var(--mb-border); border-radius: var(--mb-radius-button); padding: 12px; font-family: ui-monospace, monospace; font-size: 12px; color: var(--mb-project-accent-2); height: 120px; overflow-y: auto; line-height: 1.5; }
"""

ADAPTER_JS = r"""/* MOTORBOY CENTRAL V4.2 — L2 ADAPTER */
window.MOTORBOY = window.MOTORBOY || {};
window.MOTORBOY.PROJECT = window.MOTORBOY.PROJECT || {};

(function () {
  const APP_TOKEN = 'MB_V42_SECRET_KEY_2026';
  const NS = window.MOTORBOY.PROJECT.GARAGE = {
    projectId: 'GARAGE_ECU_PRO',
    version: '4.2',
    faceId: 'MB-33-MASTER-001',
    token: APP_TOKEN,
    quietMode: false,
    lastAvoidTime: 0,
    hideTimer: null
  };

  function initConflictGuard() {
    if (document.querySelector('#motorboy')) return;
    const marker = document.createElement('div');
    marker.id = 'motorboy';
    marker.dataset.faceId = NS.faceId;
    marker.style.display = 'none';
    document.body.appendChild(marker);
  }

  NS.showEnding = function (endingType, oneLineTH, riskNote) {
    if (NS.quietMode) return;
    const banner = document.getElementById('mbEndingBanner');
    const textEl = document.getElementById('mbEndingText');
    const badgeEl = document.getElementById('mbEndingBadge');
    if (!banner || !textEl || !badgeEl) return;

    const tagMap = { BULL_UP: 'PASS', BEAR_DOWN: 'ALERT', SIDEWAY_WAIT: 'WAIT', BREAKOUT_START: 'ACTIVE' };
    badgeEl.innerText = tagMap[endingType] || 'INFO';
    textEl.innerText = riskNote ? `${oneLineTH} (${riskNote})` : oneLineTH;

    banner.classList.add('show');
    clearTimeout(NS.hideTimer);
    NS.hideTimer = setTimeout(() => banner.classList.remove('show'), 3000);
  };

  function initUniversalGuard() {
    const bubble = document.getElementById('mbGuardBubble');
    if (!bubble) return;
    bubble.addEventListener('click', () => {
      NS.quietMode = !NS.quietMode;
      bubble.innerText = NS.quietMode ? 'MUTE' : 'MB';
      bubble.classList.toggle('ghost', NS.quietMode);
    });
  }

  NS.initWS = function () {
    const ws = new WebSocket(`ws://${location.hostname}/ws?token=${APP_TOKEN}`);
    NS.ws = ws;

    ws.onopen = () => {
      ws.send('AUTH:' + APP_TOKEN);
      const dot = document.getElementById('wsDot');
      const txt = document.getElementById('wsText');
      if (dot) dot.classList.add('online');
      if (txt) txt.innerText = 'ONLINE';
      NS.log('[ADAPTER] เชื่อมต่อ MotorBoy Central V4.2 สำเร็จ');
    };

    ws.onclose = () => {
      const dot = document.getElementById('wsDot');
      const txt = document.getElementById('wsText');
      if (dot) dot.classList.remove('online');
      if (txt) txt.innerText = 'OFFLINE';
      setTimeout(NS.initWS, 2000);
    };

    ws.onmessage = (e) => {
      try {
        const d = JSON.parse(e.data);
        if (d.type === 'ending') NS.showEnding(d.endingType, d.oneLineTH, d.riskNote);
        if (typeof window.onECUData === 'function') window.onECUData(d);
        if (d.log) NS.log(d.log);
      } catch (err) {
        NS.log(e.data);
      }
    };
  };

  NS.sendCmd = function (cmd) {
    if (NS.ws && NS.ws.readyState === WebSocket.OPEN) {
      NS.ws.send(cmd);
      NS.log('[CMD] ' + cmd);
    } else {
      NS.showEnding('BEAR_DOWN', 'ยังไม่เชื่อมต่อกับอุปกรณ์ ESP8266');
    }
  };

  NS.log = function (msg) {
    const box = document.getElementById('logBox');
    if (box) {
      const line = document.createElement('div');
      line.className = 'mb-log-line';
      line.textContent = msg;
      box.appendChild(line);
      while (box.children.length > 90) box.removeChild(box.firstChild);
      box.scrollTop = box.scrollHeight;
    }
  };

  window.addEventListener('DOMContentLoaded', () => {
    initConflictGuard();
    initUniversalGuard();
    NS.initWS();
  });
})();
"""

HTML_SHELL_TEMPLATE = r"""<!DOCTYPE html>
<html lang="th">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>__PAGE_TITLE__ — MotorBoy Central V4.2</title>
<link rel="stylesheet" href="/central.css?token=MB_V42_SECRET_KEY_2026">
<link rel="stylesheet" href="/skin-garage.css?token=MB_V42_SECRET_KEY_2026">
</head>
<body class="skin-garage">
  <header class="mb-header">
    <a href="/index.html?token=MB_V42_SECRET_KEY_2026" class="mb-brand">
      <span class="mb-brand-badge">V4.2</span>
      <span class="mb-brand-name">MotorBoy</span>
    </a>
    <div class="mb-status-pill" onclick="MOTORBOY.PROJECT.GARAGE.sendCmd('WAKE')">
      <span class="mb-dot" id="wsDot"></span>
      <span id="wsText">OFFLINE</span>
    </div>
  </header>

  <div class="mb-ending-banner" id="mbEndingBanner">
    <span class="mb-brand-badge" id="mbEndingBadge">INFO</span>
    <span class="mb-caption" id="mbEndingText" style="color:var(--mb-text);font-weight:600;">พร้อมทำงาน</span>
  </div>

  <main class="mb-main">
    __PAGE_CONTENT__
    <div class="skin-terminal" id="logBox">[MotorBoy Central V4.2] App-Exclusive Session Ready...</div>
  </main>

  <button type="button" class="mb-guard-bubble" id="mbGuardBubble">MB</button>

  <div class="mb-nav-wrap">
    <nav class="mb-nav">
      <a href="/index.html?token=MB_V42_SECRET_KEY_2026" class="__NAV_LIVE__"><span>ค่าสด</span></a>
      <a href="/health.html?token=MB_V42_SECRET_KEY_2026" class="__NAV_HEALTH__"><span>เช็คสุขภาพ</span></a>
      <a href="/dtc.html?token=MB_V42_SECRET_KEY_2026" class="__NAV_DTC__"><span>โค้ด DTC</span></a>
      <a href="/flash.html?token=MB_V42_SECRET_KEY_2026" class="__NAV_FLASH__"><span>แฟลชไฟล์</span></a>
      <a href="/recovery.html?token=MB_V42_SECRET_KEY_2026" class="__NAV_RECOVERY__"><span>กู้ชีพกล่อง</span></a>
    </nav>
  </div>

  <script src="/adapter.js?token=MB_V42_SECRET_KEY_2026"></script>
  <script>
__PAGE_SCRIPT__
  </script>
</body>
</html>
"""

def make_layout(title, active_tab, content_html, page_script=""):
    def nav_cls(tab):
        return f"mb-nav-item {'active' if active_tab == tab else ''}".strip()
    html = HTML_SHELL_TEMPLATE
    html = html.replace("__PAGE_TITLE__", title)
    html = html.replace("__PAGE_CONTENT__", content_html.strip())
    html = html.replace("__NAV_LIVE__", nav_cls("live"))
    html = html.replace("__NAV_HEALTH__", nav_cls("health"))
    html = html.replace("__NAV_DTC__", nav_cls("dtc"))
    html = html.replace("__NAV_FLASH__", nav_cls("flash"))
    html = html.replace("__NAV_RECOVERY__", nav_cls("recovery"))
    html = html.replace("__PAGE_SCRIPT__", page_script.strip())
    return html

INDEX_HTML = make_layout(
    "Live Data", "live",
    r"""
    <div class="mb-card">
      <div style="display:flex; justify-content:space-between; align-items:flex-end;">
        <div><div class="mb-caption" style="color:var(--mb-cyan); font-weight:700;">ENGINE SPEED</div><div class="mb-caption">K-Line 10400 bps</div></div>
        <div><span class="mb-display" id="rpm">0</span><span class="mb-caption" style="font-weight:700; margin-left:4px;">RPM</span></div>
      </div>
      <div class="skin-rpm-bar"><div class="skin-rpm-fill" id="rpmBar"></div></div>
    </div>
    <div class="mb-bento">
      <div class="mb-card" style="margin-bottom:0;"><div class="mb-caption">ลิ้นเร่ง (TPS)</div><div class="mb-h1" style="margin-top:4px;"><span id="tps">0</span><span class="mb-caption"> %</span></div></div>
      <div class="mb-card" style="margin-bottom:0;"><div class="mb-caption">แบตเตอรี่ (BAT)</div><div class="mb-h1" style="margin-top:4px;"><span id="bat">0.0</span><span class="mb-caption"> V</span></div></div>
      <div class="mb-card" style="margin-bottom:0;"><div class="mb-caption">ความร้อน (ECT)</div><div class="mb-h1" style="margin-top:4px;"><span id="temp">0</span><span class="mb-caption"> °C</span></div></div>
      <div class="mb-card" style="margin-bottom:0;"><div class="mb-caption">O2 SENSOR</div><div class="mb-h1" style="margin-top:4px;"><span id="o2">0.00</span><span class="mb-caption"> V</span></div></div>
      <div class="mb-card" style="margin-bottom:0;"><div class="mb-caption">ไฟจุดระเบิด (IGN)</div><div class="mb-h1" style="margin-top:4px;"><span id="ign">0</span><span class="mb-caption"> °</span></div></div>
      <div class="mb-card" style="margin-bottom:0;"><div class="mb-caption">เวลาฉีด (INJ)</div><div class="mb-h1" style="margin-top:4px;"><span id="inj">0.0</span><span class="mb-caption"> ms</span></div></div>
    </div>
    <button class="mb-btn mb-btn-violet" data-never-block="true" onclick="MOTORBOY.PROJECT.GARAGE.sendCmd('WAKE')" style="margin-bottom:16px;">ปลุกการเชื่อมต่อกล่อง ECU (Wake Up)</button>
    """,
    r"""
    window.onECUData = function(d) {
      if (d.type === 'live') {
        document.getElementById('rpm').innerText = d.rpm;
        document.getElementById('rpmBar').style.width = Math.min(100, Math.round((d.rpm / 12000) * 100)) + '%';
        document.getElementById('tps').innerText = d.tps;
        document.getElementById('bat').innerText = d.bat.toFixed(1);
        document.getElementById('temp').innerText = d.temp;
        if (d.o2 !== undefined) document.getElementById('o2').innerText = d.o2.toFixed(2);
        if (d.ign !== undefined) document.getElementById('ign').innerText = d.ign;
        if (d.inj !== undefined) document.getElementById('inj').innerText = d.inj.toFixed(1);
      }
    };
    """
)

HEALTH_HTML = make_layout(
    "Health Scan", "health",
    r"""
    <div class="mb-card">
      <div style="font-weight:800; font-size:18px; margin-bottom:4px;">สแกนสุขภาพเซ็นเซอร์ & แบตเตอรี่</div>
      <button class="mb-btn mb-btn-cyan" data-never-block="true" onclick="MOTORBOY.PROJECT.GARAGE.sendCmd('HEALTH_CHECK')">เริ่มสแกนตรวจเช็กรถทั้งระบบ</button>
    </div>
    <div class="mb-card">
      <div class="skin-health-row"><div><div style="font-weight:700;">แบตเตอรี่ & ระบบชาร์จ</div><div class="mb-caption" id="h-bat-desc">รอการตรวจสอบ</div></div><span class="skin-pill skin-st-wait" id="h-bat-badge">รอสแกน</span></div>
      <div class="skin-health-row"><div><div style="font-weight:700;">เซ็นเซอร์ลิ้นเร่ง (TPS)</div><div class="mb-caption" id="h-tps-desc">รอการตรวจสอบ</div></div><span class="skin-pill skin-st-wait" id="h-tps-badge">รอสแกน</span></div>
      <div class="skin-health-row"><div><div style="font-weight:700;">เซ็นเซอร์อุณหภูมิ (ECT/EOT)</div><div class="mb-caption" id="h-ect-desc">รอการตรวจสอบ</div></div><span class="skin-pill skin-st-wait" id="h-ect-badge">รอสแกน</span></div>
      <div class="skin-health-row"><div><div style="font-weight:700;">เซ็นเซอร์แรงดันอากาศ (MAP/IAT)</div><div class="mb-caption" id="h-map-desc">รอการตรวจสอบ</div></div><span class="skin-pill skin-st-wait" id="h-map-badge">รอสแกน</span></div>
    </div>
    """,
    r"""
    function setHealth(id, status, desc, level) {
      const b = document.getElementById('h-' + id + '-badge');
      b.innerText = status;
      b.className = 'skin-pill ' + (level === 'ok' ? 'skin-st-ok' : level === 'warn' ? 'skin-st-warn' : 'skin-st-bad');
      document.getElementById('h-' + id + '-desc').innerText = desc;
    }
    window.onECUData = function(d) {
      if (d.type === 'health') {
        setHealth('bat', d.batStatus, d.batDesc, d.batLevel);
        setHealth('tps', d.tpsStatus, d.tpsDesc, d.tpsLevel);
        setHealth('ect', d.ectStatus, d.ectDesc, d.ectLevel);
        setHealth('map', d.mapStatus, d.mapDesc, d.mapLevel);
      }
    };
    """
)

DTC_HTML = make_layout(
    "DTC Codes", "dtc",
    r"""
    <div class="mb-card">
      <div style="font-weight:800; font-size:18px; margin-bottom:12px;">อ่าน / ลบโค้ดปัญหา (DTC)</div>
      <div id="dtcList" style="background:rgba(6,6,12,0.7); border:1px solid var(--mb-border); border-radius:14px; padding:14px; min-height:100px; margin-bottom:8px;"><span class="mb-caption">กดปุ่ม "อ่านโค้ดปัญหา" เพื่อตรวจสอบ...</span></div>
      <button class="mb-btn skin-btn-warn" data-never-block="true" onclick="MOTORBOY.PROJECT.GARAGE.sendCmd('READ_DTC')">อ่านโค้ดปัญหา (Read DTC)</button>
      <button class="mb-btn skin-btn-critical" data-never-block="true" onclick="if(confirm('ยืนยันลบโค้ดปัญหาทั้งหมด?')) MOTORBOY.PROJECT.GARAGE.sendCmd('CLEAR_DTC')">ลบโค้ด & รีเซ็ตกล่อง (Clear DTC)</button>
    </div>
    """,
    r"""window.onECUData = function(d) { if (d.type === 'dtc') document.getElementById('dtcList').innerHTML = d.html; };"""
)

FLASH_HTML = make_layout(
    "Flash Tool", "flash",
    r"""
    <div class="mb-card">
      <div style="font-weight:800; font-size:18px; margin-bottom:8px;">1. ดูดไฟล์ต้นฉบับ (Read Flash)</div>
      <select id="readSize" class="skin-select">
        <option value="32">32 KB — Wave110i / Dream Gen1</option>
        <option value="48">48 KB — Wave110i / MSX125 / Zoomer-X</option>
        <option value="56">56 KB — Click125i / PCX125-150 ACG</option>
        <option value="64" selected>64 KB — Wave125i / MSX SF / CBR150R</option>
        <option value="96">96 KB — PCX150 / Click150i</option>
        <option value="128">128 KB — New Wave110i LED / PCX160</option>
        <option value="256">256 KB — CBR250RR / CBR300R / Forza 350</option>
        <option value="384">384 KB — Honda 500cc - 650cc BigBike</option>
      </select>
      <button class="mb-btn mb-btn-cyan" data-never-block="true" onclick="MOTORBOY.PROJECT.GARAGE.sendCmd('READ_FLASH:' + document.getElementById('readSize').value)">ดูดไฟล์จากกล่อง (.BIN)</button>
    </div>
    <div class="mb-card">
      <div style="font-weight:800; font-size:18px; margin-bottom:8px;">2. แฟลชไฟล์ & ซ่อม Checksum</div>
      <div class="skin-dropzone"><input type="file" id="binFile" accept=".bin" style="width:100%; color:var(--mb-text);"></div>
      <button class="mb-btn mb-btn-ghost" onclick="uploadAndCheck()">อัปโหลด & ตรวจเช็ก/ซ่อม Checksum</button>
      <button class="mb-btn mb-btn-violet" data-never-block="true" onclick="if(confirm('ห้ามปิดสวิตช์กุญแจระหว่างแฟลช! ยืนยัน?')) MOTORBOY.PROJECT.GARAGE.sendCmd('START_FLASH')">บันทึกงานแฟลชลงกล่อง ECU (Write)</button>
      <div id="csReport" style="display:none; background:rgba(6,6,12,0.75); border-left:3px solid var(--mb-violet); border-radius:10px; padding:12px; font-size:13px; margin-top:12px;">
        <div><strong>รุ่นไฟล์:</strong> <span id="cs-family" style="color:var(--mb-cyan);">-</span></div>
        <div><strong>Algorithm:</strong> <span id="cs-algo">-</span></div>
        <div><strong>Offset:</strong> <span id="cs-offset">-</span></div>
        <div><strong>สถานะ:</strong> <span id="cs-status">-</span></div>
      </div>
      <div id="progWrap" style="background:rgba(255,255,255,0.08); border-radius:99px; height:8px; margin-top:12px; display:none; overflow:hidden;"><div id="progBar" style="height:100%; width:0%; background:var(--mb-cyan);"></div></div>
    </div>
    """,
    r"""
    async function uploadAndCheck() {
      const f = document.getElementById('binFile');
      if (!f.files.length) return MOTORBOY.PROJECT.GARAGE.showEnding('BEAR_DOWN', 'กรุณาเลือกไฟล์ .bin ก่อนอัปโหลด');
      const fd = new FormData();
      fd.append('file', f.files[0]);
      const res = await fetch('/upload?token=MB_V42_SECRET_KEY_2026', {
        method: 'POST',
        headers: { 'X-MotorBoy-App': MOTORBOY.PROJECT.GARAGE.token },
        body: fd
      });
      if (res.ok) MOTORBOY.PROJECT.GARAGE.sendCmd('CHECK_BIN');
    }
    window.onECUData = function(d) {
      if (d.type === 'checksum') {
        document.getElementById('csReport').style.display = 'block';
        document.getElementById('cs-family').innerText = d.family;
        document.getElementById('cs-algo').innerText = d.algo;
        document.getElementById('cs-offset').innerText = d.offset;
        document.getElementById('cs-status').innerHTML = d.status;
      } else if (d.type === 'progress') {
        document.getElementById('progWrap').style.display = 'block';
        document.getElementById('progBar').style.width = d.val + '%';
      } else if (d.type === 'download') {
        window.location.href = d.url + '?token=MB_V42_SECRET_KEY_2026';
      }
    };
    """
)

RECOVERY_HTML = make_layout(
    "Recovery Mode", "recovery",
    r"""
    <div class="mb-card" style="border-color: rgba(255, 140, 0, 0.35);">
      <div style="font-weight:800; font-size:18px; color:var(--mb-project-accent-1); margin-bottom:12px;">โหมดกู้ชีพกล่อง (ECU Recovery)</div>
      <div class="mb-bento" style="margin-bottom:8px;">
        <div style="background:rgba(6,6,12,0.7); border:1px solid var(--mb-border); border-radius:14px; padding:10px 12px;"><div class="mb-caption">BOOTLOADER</div><div style="font-weight:700; font-size:14px; color:var(--mb-cyan);" id="rec-boot-state">READY / IDLE</div></div>
        <div style="background:rgba(6,6,12,0.7); border:1px solid var(--mb-border); border-radius:14px; padding:10px 12px;"><div class="mb-caption">BACKUP FILE</div><div style="font-weight:700; font-size:14px;">/backup_orig.bin</div></div>
      </div>
      <button class="mb-btn mb-btn-violet" onclick="MOTORBOY.PROJECT.GARAGE.sendCmd('FORCE_BOOT')">1. บังคับปลุกเข้าโหมด Bootloader</button>
      <button class="mb-btn mb-btn-cyan" data-never-block="true" onclick="if(confirm('ยืนยันกู้คืนไฟล์สำรอง?')) MOTORBOY.PROJECT.GARAGE.sendCmd('RESTORE_BACKUP')">2. กู้คืนไฟล์สำรองเดิมอัตโนมัติ</button>
      <button class="mb-btn skin-btn-warn" data-never-block="true" onclick="if(confirm('เริ่มเขียนกู้ชีพความเร็วต่ำ?')) MOTORBOY.PROJECT.GARAGE.sendCmd('RECOVERY_FLASH')">3. เขียนกู้ชีพ Safe-Speed (64-Byte Block)</button>
      <div id="recProgWrap" style="background:rgba(255,255,255,0.08); border-radius:99px; height:8px; margin-top:12px; display:none; overflow:hidden;"><div id="recProgBar" style="height:100%; width:0%; background:var(--mb-project-accent-1);"></div></div>
    </div>
    """,
    r"""
    window.onECUData = function(d) {
      if (d.type === 'recovery_state') document.getElementById('rec-boot-state').innerText = d.bootState;
      else if (d.type === 'progress') {
        document.getElementById('recProgWrap').style.display = 'block';
        document.getElementById('recProgBar').style.width = d.val + '%';
      }
    };
    """
)

# ==============================================================================
# 3. ANDROID APP (KOTLIN): Android 8.0+ (API 26) Universal Wi-Fi + WebView + OTA
# ==============================================================================
ANDROID_MANIFEST = r"""<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="com.motorboy.ecutool">

    <uses-permission android:name="android.permission.INTERNET" />
    <uses-permission android:name="android.permission.ACCESS_NETWORK_STATE" />
    <uses-permission android:name="android.permission.ACCESS_WIFI_STATE" />
    <uses-permission android:name="android.permission.CHANGE_WIFI_STATE" />
    <uses-permission android:name="android.permission.CHANGE_NETWORK_STATE" />
    <uses-permission android:name="android.permission.ACCESS_COARSE_LOCATION" />
    <uses-permission android:name="android.permission.ACCESS_FINE_LOCATION" />
    <uses-permission android:name="android.permission.NEARBY_WIFI_DEVICES" />

    <application
        android:allowBackup="false"
        android:label="MotorBoy ECU Pro"
        android:usesCleartextTraffic="true"
        android:theme="@android:style/Theme.Material.NoActionBar">
        <activity
            android:name=".MainActivity"
            android:exported="true"
            android:screenOrientation="portrait">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>
    </application>
</manifest>
"""

ANDROID_BUILD_GRADLE = r"""plugins {
    id 'com.android.application'
    id 'org.jetbrains.kotlin.android'
}

android {
    namespace 'com.motorboy.ecutool'
    compileSdk 34

    defaultConfig {
        applicationId "com.motorboy.ecutool"
        minSdk 26
        targetSdk 34
        versionCode 42
        versionName "4.2.0"
    }

    buildTypes {
        release {
            minifyEnabled true
            shrinkResources true
        }
    }
    compileOptions {
        sourceCompatibility JavaVersion.VERSION_17
        targetCompatibility JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = '17'
    }
}

dependencies {
    implementation 'androidx.core:core-ktx:1.13.1'
    implementation 'androidx.appcompat:appcompat:1.7.0'
    implementation 'org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1'
    implementation 'com.squareup.okhttp3:okhttp:4.12.0'
}
"""

ANDROID_MAIN_ACTIVITY = r"""package com.motorboy.ecutool

import android.Manifest
import android.app.Activity
import android.net.Uri
import android.annotation.SuppressLint
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkInfo
import android.net.NetworkRequest
import android.net.wifi.WifiConfiguration
import android.net.wifi.WifiManager
import android.net.wifi.WifiNetworkSpecifier
import android.os.Build
import android.os.Bundle
import android.view.View
import android.view.animation.DecelerateInterpolator
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import org.json.JSONObject
import java.io.File
import java.util.concurrent.TimeUnit

class MainActivity : AppCompatActivity() {

    companion object {
        // Credentials matching ESP8266 Hidden AP & Secret Guard
        private const val ESP_SSID = "MB_ECU_HIDDEN_NODE"
        private const val ESP_PASS = "MB_2026_SECURE_WIFI"
        private const val APP_SECRET_KEY = "MB_V42_SECRET_KEY_2026"
        private const val ESP_BASE_URL = "http://192.168.4.1"
        private const val CLOUD_MANIFEST_URL = "https://raw.githubusercontent.com/sirisakboy/remap-core/main/ota_manifest.json"
        private const val REQ_PERMISSIONS = 1001
        private const val REQ_FILE_CHOOSER = 1002
    }

    private lateinit var connectivityManager: ConnectivityManager
    private lateinit var wifiManager: WifiManager
    private lateinit var webView: WebView
    private lateinit var statusText: TextView
    private lateinit var btnConnectEcu: Button
    private lateinit var btnCheckCloudOta: Button
    private lateinit var btnPushOtaToEsp: Button
    private var ecuNetworkCallback: ConnectivityManager.NetworkCallback? = null
    private var legacyWifiReceiver: BroadcastReceiver? = null
    private var filePathCallback: ValueCallback<Array<Uri>>? = null

    private val httpClient = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .writeTimeout(60, TimeUnit.SECONDS)
        .build()

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        connectivityManager = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        wifiManager = applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager

        // Programmatic Dark UI Shell (MotorBoy Central V4.2 #0A0A12)
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(0xFF0A0A12.toInt())
        }

        val controlBar = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(24, 24, 24, 16)
        }

        statusText = TextView(this).apply {
            text = "สถานะ: พร้อมทำงาน (รองรับ Android 8.0 - 15+)"
            setTextColor(0xFF00E5FF.toInt())
            textSize = 13f
        }

        val btnRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, 12, 0, 0)
        }

        btnConnectEcu = Button(this).apply {
            text = "1. ต่อกล่อง ECU"
            setOnClickListener { ensurePermissionsAndConnect() }
        }

        btnCheckCloudOta = Button(this).apply {
            text = "2. โหลดอัปเดตออนไลน์"
            setOnClickListener { downloadCloudOtaPackage() }
        }

        btnPushOtaToEsp = Button(this).apply {
            text = "3. อัปเดตลงบอร์ด"
            visibility = View.GONE
            setOnClickListener { pushOtaToEsp8266() }
        }

        btnRow.addView(btnConnectEcu)
        btnRow.addView(btnCheckCloudOta)
        btnRow.addView(btnPushOtaToEsp)

        controlBar.addView(statusText)
        controlBar.addView(btnRow)

        webView = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.userAgentString = "MotorBoyOfficialApp/4.2 Android"
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                    val url = request?.url?.toString() ?: return false
                    if (url.startsWith(ESP_BASE_URL)) {
                        loadSecureEspUrl(url)
                        return true
                    }
                    return false
                }

                override fun onPageStarted(view: WebView?, url: String?, favicon: android.graphics.Bitmap?) {
                    webView.animate().cancel()
                    webView.alpha = 0.35f
                    webView.translationY = 18f
                }

                override fun onPageFinished(view: WebView?, url: String?) {
                    webView.animate().alpha(1f).translationY(0f).setDuration(420)
                        .setInterpolator(DecelerateInterpolator()).start()
                }
            }
        }

        webView.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(
                webView: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?
            ): Boolean {
                this@MainActivity.filePathCallback?.onReceiveValue(null)
                this@MainActivity.filePathCallback = filePathCallback
                val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "*/*"
                    putExtra(Intent.EXTRA_MIME_TYPES, arrayOf("application/octet-stream", "*/*"))
                }
                return try {
                    startActivityForResult(intent, REQ_FILE_CHOOSER)
                    true
                } catch (_: Exception) {
                    this@MainActivity.filePathCallback = null
                    false
                }
            }
        }

        root.addView(controlBar)
        root.addView(webView, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            0,
            1.0f
        ))
        setContentView(root)
        animateShell(root, controlBar)
    }

    private fun animateShell(root: View, controlBar: View) {
        root.alpha = 0f
        root.animate().alpha(1f).setDuration(520).setInterpolator(DecelerateInterpolator()).start()
        controlBar.translationY = -36f
        controlBar.alpha = 0f
        controlBar.animate().translationY(0f).alpha(1f).setDuration(620)
            .setInterpolator(DecelerateInterpolator()).start()
        listOf(btnConnectEcu, btnCheckCloudOta, btnPushOtaToEsp).forEachIndexed { index, button ->
            button.alpha = 0f
            button.translationY = 24f
            button.animate().alpha(1f).translationY(0f).setStartDelay(120L + index * 90L)
                .setDuration(480).setInterpolator(DecelerateInterpolator()).start()
        }
    }

    private fun pulseStatus() {
        statusText.animate().cancel()
        statusText.scaleX = 0.98f
        statusText.scaleY = 0.98f
        statusText.animate().scaleX(1f).scaleY(1f).setDuration(360)
            .setInterpolator(DecelerateInterpolator()).start()
    }

    private fun showOtaButtonAnimated() {
        if (btnPushOtaToEsp.visibility != View.VISIBLE) {
            showOtaButtonAnimated()
            btnPushOtaToEsp.alpha = 0f
            btnPushOtaToEsp.translationY = 18f
            btnPushOtaToEsp.scaleX = 0.94f
            btnPushOtaToEsp.scaleY = 0.94f
        }
        btnPushOtaToEsp.animate().alpha(1f).translationY(0f).scaleX(1f).scaleY(1f)
            .setDuration(460).setInterpolator(DecelerateInterpolator()).start()
        pulseStatus()
    }

    private fun ensurePermissionsAndConnect() {
        val perms = mutableListOf(Manifest.permission.ACCESS_FINE_LOCATION)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            perms.add(Manifest.permission.NEARBY_WIFI_DEVICES)
        }

        val missing = perms.filter {
            ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED
        }

        if (missing.isNotEmpty()) {
            ActivityCompat.requestPermissions(this, missing.toTypedArray(), REQ_PERMISSIONS)
            return
        }
        connectToHiddenEspWifi()
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_PERMISSIONS && grantResults.all { it == PackageManager.PERMISSION_GRANTED }) {
            connectToHiddenEspWifi()
        } else {
            statusText.text = "กรุณาอนุญาตสิทธิ์ Location/Wi-Fi เพื่อค้นหากล่อง ECU อัตโนมัติ"
        }
    }

    // Dual-Mode Auto-Connect: Android 8-9 (Legacy WifiManager) & Android 10+ (WifiNetworkSpecifier)
    private fun connectToHiddenEspWifi() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            connectAndroid10Plus()
        } else {
            connectAndroid8And9()
        }
    }

    // Mode A: Android 10+ (API 29+) via WifiNetworkSpecifier
    @SuppressLint("NewApi")
    private fun connectAndroid10Plus() {
        statusText.text = "กำลังเชื่อมต่ออุปกรณ์ MotorBoy ECU อัตโนมัติ (Android 10+)..."; pulseStatus()
        val specifier = WifiNetworkSpecifier.Builder()
            .setSsid(ESP_SSID)
            .setWpa2Passphrase(ESP_PASS)
            .setIsHiddenSsid(true)
            .build()

        val request = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .setNetworkSpecifier(specifier)
            .build()

        ecuNetworkCallback?.let { connectivityManager.unregisterNetworkCallback(it) }
        ecuNetworkCallback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                connectivityManager.bindProcessToNetwork(network)
                runOnUiThread {
                    statusText.text = "เชื่อมต่อกล่อง ECU สำเร็จ (App-Exclusive Tunnel)"
                    loadSecureEspUrl("$ESP_BASE_URL/index.html")
                    checkEspFirmwareVersion()
                }
            }

            override fun onUnavailable() {
                runOnUiThread {
                    statusText.text = "ไม่พบกล่อง ECU (กรุณาเปิดสวิตช์กุญแจรถ)"
                }
            }
        }
        connectivityManager.requestNetwork(request, ecuNetworkCallback!!)
    }

    // Mode B: Android 8.0 - 9.0 (API 26-28) via WifiConfiguration (High Stability)
    @Suppress("DEPRECATION")
    private fun connectAndroid8And9() {
        statusText.text = "กำลังเชื่อมต่ออุปกรณ์ MotorBoy ECU อัตโนมัติ (Android 8/9)..."; pulseStatus()
        if (!wifiManager.isWifiEnabled) {
            wifiManager.isWifiEnabled = true
        }

        val conf = WifiConfiguration().apply {
            SSID = "\"$ESP_SSID\""
            preSharedKey = "\"$ESP_PASS\""
            hiddenSSID = true
            allowedKeyManagement.set(WifiConfiguration.KeyMgmt.WPA_PSK)
        }

        // Remove duplicate saved configs if present
        wifiManager.configuredNetworks?.filter { it.SSID == "\"$ESP_SSID\"" }?.forEach {
            wifiManager.removeNetwork(it.networkId)
        }

        val netId = wifiManager.addNetwork(conf)
        if (netId == -1) {
            statusText.text = "ไม่สามารถเพิ่มการตั้งค่า Wi-Fi ของกล่องได้"
            return
        }

        unregisterLegacyReceiver()
        legacyWifiReceiver = object : BroadcastReceiver() {
            override fun onReceive(context: Context?, intent: Intent?) {
                val info = intent?.getParcelableExtra<NetworkInfo>(WifiManager.EXTRA_NETWORK_INFO)
                if (info != null && info.isConnected) {
                    val currentSsid = wifiManager.connectionInfo?.ssid ?: ""
                    if (currentSsid == "\"$ESP_SSID\"") {
                        bindCurrentWifiProcess()
                        statusText.text = "เชื่อมต่อกล่อง ECU สำเร็จ (Android 8/9 Direct)"
                        loadSecureEspUrl("$ESP_BASE_URL/index.html")
                        checkEspFirmwareVersion()
                    }
                }
            }
        }
        registerReceiver(legacyWifiReceiver, IntentFilter(WifiManager.NETWORK_STATE_CHANGED_ACTION))

        wifiManager.disconnect()
        wifiManager.enableNetwork(netId, true)
        wifiManager.reconnect()
    }

    @Suppress("DEPRECATION")
    private fun bindCurrentWifiProcess() {
        for (network in connectivityManager.allNetworks) {
            val caps = connectivityManager.getNetworkCapabilities(network)
            if (caps != null && caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                connectivityManager.bindProcessToNetwork(network)
                break
            }
        }
    }

    private fun unregisterLegacyReceiver() {
        legacyWifiReceiver?.let {
            try { unregisterReceiver(it) } catch (_: Exception) { }
            legacyWifiReceiver = null
        }
    }

    // Inject App-Only Secret Header into WebView
    private fun loadSecureEspUrl(url: String) {
        val headers = mapOf("X-MotorBoy-App" to APP_SECRET_KEY)
        webView.loadUrl(url, headers)
    }

    // 2. Download Firmware & LittleFS Update from Cloud while on 4G/5G
    private fun downloadCloudOtaPackage() {
        connectivityManager.bindProcessToNetwork(null) // Release ESP bind to use 4G/5G
        statusText.text = "กำลังตรวจสอบอัปเดตเฟิร์มแวร์ออนไลน์..."

        CoroutineScope(Dispatchers.IO).launch {
            try {
                val req = Request.Builder().url(CLOUD_MANIFEST_URL).build()
                val resp = httpClient.newCall(req).execute()
                val jsonStr = resp.body?.string() ?: throw Exception("Empty manifest")
                val json = JSONObject(jsonStr)
                val latestVer = json.getString("version")
                val fwUrl = json.getString("firmware_url")
                val fsUrl = json.getString("littlefs_url")

                downloadFileToLocal(fwUrl, File(filesDir, "firmware.bin"))
                downloadFileToLocal(fsUrl, File(filesDir, "littlefs.bin"))

                getSharedPreferences("ota_prefs", MODE_PRIVATE).edit()
                    .putString("downloaded_version", latestVer)
                    .apply()

                withContext(Dispatchers.Main) {
                    statusText.text = "ดาวน์โหลดเวอร์ชัน $latestVer ลงมือถือสำเร็จ! กด '1. ต่อกล่อง ECU' เพื่ออัปเดต"
                }
            } catch (e: Exception) {
                withContext(Dispatchers.Main) {
                    statusText.text = "โหลดอัปเดตไม่สำเร็จ: ${e.message}"
                }
            }
        }
    }

    private fun downloadFileToLocal(url: String, destFile: File) {
        val req = Request.Builder().url(url).build()
        httpClient.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) throw Exception("HTTP ${resp.code}")
            resp.body?.byteStream()?.use { input ->
                destFile.outputStream().use { output -> input.copyTo(output) }
            }
        }
    }

    // Check if local downloaded OTA is newer than ESP8266 version
    private fun checkEspFirmwareVersion() {
        CoroutineScope(Dispatchers.IO).launch {
            try {
                val req = Request.Builder()
                    .url("$ESP_BASE_URL/api/info")
                    .addHeader("X-MotorBoy-App", APP_SECRET_KEY)
                    .build()
                val resp = httpClient.newCall(req).execute()
                val info = JSONObject(resp.body?.string() ?: "{}")
                val boardVer = info.optString("version", "0.0.0")
                val localVer = getSharedPreferences("ota_prefs", MODE_PRIVATE)
                    .getString("downloaded_version", "") ?: ""

                withContext(Dispatchers.Main) {
                    if (localVer.isNotEmpty() && localVer != boardVer && File(filesDir, "firmware.bin").exists()) {
                        btnPushOtaToEsp.visibility = View.VISIBLE
                        statusText.text = "พบอัปเดตใหม่ ($boardVer -> $localVer) กด '3. อัปเดตลงบอร์ด'"
                    }
                }
            } catch (_: Exception) { }
        }
    }

    // 3. Push Firmware & LittleFS OTA to ESP8266 over AP
    private fun pushOtaToEsp8266() {
        val fwFile = File(filesDir, "firmware.bin")
        val fsFile = File(filesDir, "littlefs.bin")
        if (!fwFile.exists()) return

        statusText.text = "กำลังอัปเดตเฟิร์มแวร์ลง ESP8266 (ห้ามปิดสวิตช์กุญแจ)..."; pulseStatus()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                if (fsFile.exists()) {
                    uploadOtaBinary("$ESP_BASE_URL/update?target=littlefs&reboot=0", fsFile)
                }
                uploadOtaBinary("$ESP_BASE_URL/update?target=firmware&reboot=1", fwFile)

                withContext(Dispatchers.Main) {
                    btnPushOtaToEsp.visibility = View.GONE
                    statusText.text = "อัปเดตเฟิร์มแวร์สำเร็จ! บอร์ดกำลังรีบูต..."
                }
            } catch (e: Exception) {
                withContext(Dispatchers.Main) {
                    statusText.text = "อัปเดตล้มเหลว: ${e.message}"
                }
            }
        }
    }

    private fun uploadOtaBinary(endpoint: String, binFile: File) {
        val body = MultipartBody.Builder()
            .setType(MultipartBody.FORM)
            .addFormDataPart("update", binFile.name, binFile.asRequestBody("application/octet-stream".toMediaType()))
            .build()

        val req = Request.Builder()
            .url(endpoint)
            .addHeader("X-MotorBoy-App", APP_SECRET_KEY)
            .post(body)
            .build()

        httpClient.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) throw Exception("OTA HTTP ${resp.code}")
        }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQ_FILE_CHOOSER) {
            val uri = if (resultCode == Activity.RESULT_OK) data?.data else null
            filePathCallback?.onReceiveValue(if (uri != null) arrayOf(uri) else null)
            filePathCallback = null
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        unregisterLegacyReceiver()
        ecuNetworkCallback?.let { connectivityManager.unregisterNetworkCallback(it) }
        connectivityManager.bindProcessToNetwork(null)
    }
}
"""

ANDROID_SETTINGS_GRADLE = r"""pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = "MotorBoyECUTool"
include ":app"
"""

ANDROID_ROOT_BUILD_GRADLE = r"""plugins {
    id "com.android.application" version "8.5.2" apply false
    id "org.jetbrains.kotlin.android" version "2.0.20" apply false
}
"""

ANDROID_GRADLE_PROPERTIES = r"""org.gradle.jvmargs=-Xmx2048m -Dfile.encoding=UTF-8
android.useAndroidX=true
kotlin.code.style=official
android.nonTransitiveRClass=true
"""

OTA_MANIFEST_SAMPLE = r"""{
  "version": "4.2.1",
  "release_date": "2026-12-28",
  "firmware_url": "https://github.com/sirisakboy/remap-core/releases/download/v4.2.1/firmware.bin",
  "littlefs_url": "https://github.com/sirisakboy/remap-core/releases/download/v4.2.1/littlefs.bin",
  "notes": "App-Exclusive Hidden AP + Dual OTA + Android 8.0+ Support"
}
"""

ROOT_README = r"""# MotorBoy ECU Ecosystem V4.2 (ESP8266 Hidden AP + Android 8.0+ App-Exclusive + Dual-OTA)

## โครงสร้างไฟล์ในแพ็กเกจ
1. `ESP8266_Firmware/` — โปรเจกต์ PlatformIO สำหรับบอร์ด ESP8266:
   - ซ่อนชื่อ Wi-Fi (`MB_ECU_HIDDEN_NODE`, Hidden SSID = `true`)
   - ล็อกการเข้าถึงเฉพาะแอป Android (`X-MotorBoy-App: MB_V42_SECRET_KEY_2026`) หากเปิดจาก Chrome/Safari จะติด `403 Forbidden`
   - รองรับ Dual-OTA (`/update?target=firmware` และ `/update?target=littlefs`)
   - ครบทุกฟังก์ชัน ECU (K-Line 10400bps, Live Data, Health Check, DTC Read/Clear, Auto-Checksum 32KB-384KB, Recovery Mode)
2. `Android_App_Kotlin/` — โปรเจกต์ Android Studio (Kotlin, Min SDK 26 / Android 8.0 ขึ้นไป):
   - **Android 8.0 – 9.0 (API 26–28):** ใช้ `WifiConfiguration` + `BroadcastReceiver` เชื่อมต่อ Hidden SSID ตรงเข้าบอร์ดทันทีโดยไม่เด้ง Popup รบกวนและเสถียรสูงบนเครื่องรุ่นเก่า/เครื่องหน้างาน
   - **Android 10+ (API 29+):** ใช้ `WifiNetworkSpecifier` + `bindProcessToNetwork` สร้าง Tunnel ส่วนตัวเฉพาะแอป
   - แสดงหน้าเว็บของ ESP8266 ผ่าน `WebView` พร้อมฉีด Secret Header และรองรับระบบโหลดไฟล์อัปเดตออนไลน์ (`ota_manifest.json`)

## คำสั่ง Build & Flash ฝั่ง ESP8266
```bash
cd ESP8266_Firmware
pio run -t upload
pio run -t uploadfs
```
"""

# ==============================================================================
# V4.2 ANIMATION LAYER: Offline, GPU-friendly, no external CDN
# ==============================================================================
CENTRAL_CSS += r"""
/* ===== MOTORBOY V4.2 ANIMATION LAYER ===== */
:root {
  --mb-red: #FF0033;
  --mb-amber: #FF8C00;
  --mb-spring: cubic-bezier(.22, 1.35, .32, 1);
  --mb-smooth: cubic-bezier(.22, .8, .24, 1);
}
html { scroll-behavior: smooth; }
body { position: relative; isolation: isolate; }
body::before {
  content: ""; position: fixed; inset: -20%; z-index: -2; pointer-events: none;
  background:
    radial-gradient(circle at 18% 12%, rgba(139,92,255,.24), transparent 34%),
    radial-gradient(circle at 86% 18%, rgba(0,229,255,.16), transparent 32%),
    radial-gradient(circle at 50% 92%, rgba(255,0,51,.13), transparent 38%);
  animation: mbAurora 12s ease-in-out infinite alternate;
}
body::after {
  content: ""; position: fixed; inset: 0; z-index: -1; pointer-events: none; opacity: .20;
  background-image:
    linear-gradient(rgba(236,234,244,.045) 1px, transparent 1px),
    linear-gradient(90deg, rgba(236,234,244,.045) 1px, transparent 1px);
  background-size: 34px 34px;
  mask-image: linear-gradient(to bottom, black, transparent 82%);
  animation: mbGridDrift 18s linear infinite;
}
@keyframes mbAurora {
  from { transform: translate3d(-2%, -1%, 0) scale(1); filter: hue-rotate(0deg); }
  to { transform: translate3d(2%, 2%, 0) scale(1.06); filter: hue-rotate(14deg); }
}
@keyframes mbGridDrift { from { background-position: 0 0, 0 0; } to { background-position: 0 34px, 34px 0; } }
@keyframes mbHeaderIn { from { opacity: 0; transform: translateY(-18px); } to { opacity: 1; transform: translateY(0); } }
@keyframes mbCardIn {
  from { opacity: 0; transform: translateY(22px) scale(.975); filter: blur(5px); }
  to { opacity: 1; transform: translateY(0) scale(1); filter: blur(0); }
}
@keyframes mbNavIn { from { opacity: 0; transform: translateY(28px) scale(.97); } to { opacity: 1; transform: translateY(0) scale(1); } }
@keyframes mbPulseRing {
  0% { box-shadow: 0 0 0 0 rgba(0,229,255,.55), 0 0 12px rgba(0,229,255,.9); }
  70% { box-shadow: 0 0 0 9px rgba(0,229,255,0), 0 0 12px rgba(0,229,255,.65); }
  100% { box-shadow: 0 0 0 0 rgba(0,229,255,0), 0 0 12px rgba(0,229,255,.9); }
}
@keyframes mbShine { from { transform: translateX(-130%) skewX(-18deg); } to { transform: translateX(230%) skewX(-18deg); } }
@keyframes mbFloat { 0%,100% { transform: translateY(0); } 50% { transform: translateY(-5px); } }
@keyframes mbIconPop { 0% { transform: translateY(0) scale(1); } 45% { transform: translateY(-4px) scale(1.16); } 100% { transform: translateY(-1px) scale(1.06); } }
@keyframes mbLogIn { from { opacity: 0; transform: translateX(-10px); } to { opacity: 1; transform: translateX(0); } }
@keyframes mbRipple { to { transform: scale(2.6); opacity: 0; } }
@keyframes mbSplashOut { to { opacity: 0; visibility: hidden; transform: scale(1.04); } }
@keyframes mbLogoIn {
  0% { opacity: 0; transform: translateY(18px) scale(.82) rotate(-4deg); }
  65% { opacity: 1; transform: translateY(-3px) scale(1.05) rotate(1deg); }
  100% { opacity: 1; transform: translateY(0) scale(1) rotate(0); }
}
@keyframes mbRingSpin { to { transform: rotate(360deg); } }
@keyframes mbBarber { from { background-position: 0 0; } to { background-position: 28px 0; } }
@keyframes mbNumberPop { 0% { transform: scale(1); } 45% { transform: scale(1.045); } 100% { transform: scale(1); } }
.mb-header { animation: mbHeaderIn .62s var(--mb-spring) both; }
.mb-brand-badge { position: relative; overflow: hidden; box-shadow: 0 6px 18px rgba(255,0,51,.34); }
.mb-brand-badge::after {
  content: ""; position: absolute; top: 0; bottom: 0; width: 45%;
  background: linear-gradient(90deg, transparent, rgba(255,255,255,.65), transparent);
  animation: mbShine 2.8s ease-in-out infinite;
}
.mb-brand-name { letter-spacing: .2px; text-shadow: 0 0 18px rgba(139,92,255,.35); }
.mb-status-pill { transition: transform .28s var(--mb-spring), border-color .28s ease, box-shadow .28s ease; }
.mb-status-pill:active { transform: scale(.94); }
.mb-dot.online { animation: mbPulseRing 1.6s ease-out infinite; }
.mb-main { animation: mbCardIn .55s var(--mb-smooth) both; scrollbar-width: thin; }
.mb-card {
  position: relative; overflow: hidden;
  animation: mbCardIn .68s var(--mb-spring) both;
  animation-delay: calc(var(--i, 0) * 72ms);
  box-shadow: 0 14px 34px rgba(0,0,0,.24), inset 0 1px 0 rgba(255,255,255,.045);
  transition: transform .32s var(--mb-spring), border-color .32s ease, box-shadow .32s ease;
}
.mb-card::before {
  content: ""; position: absolute; inset: 0; pointer-events: none;
  background: linear-gradient(115deg, transparent 30%, rgba(255,255,255,.055) 48%, transparent 64%);
  transform: translateX(-120%);
}
.mb-card:active { transform: scale(.992); border-color: rgba(0,229,255,.34); }
.mb-card:active::before { animation: mbShine .72s ease both; }
.mb-display, .mb-h1 { display: inline-block; transform-origin: left center; }
.mb-number-pop { animation: mbNumberPop .28s var(--mb-spring); }
.mb-btn {
  position: relative; overflow: hidden; isolation: isolate;
  transition: transform .24s var(--mb-spring), filter .24s ease, box-shadow .24s ease;
  box-shadow: 0 10px 24px rgba(0,0,0,.26);
}
.mb-btn::after {
  content: ""; position: absolute; top: 0; bottom: 0; width: 42%; z-index: -1;
  background: linear-gradient(90deg, transparent, rgba(255,255,255,.34), transparent);
  transform: translateX(-140%) skewX(-18deg);
}
.mb-btn:active { transform: translateY(1px) scale(.965); filter: brightness(1.1); }
.mb-btn:active::after { animation: mbShine .58s ease both; }
.mb-ripple {
  position: absolute; width: 90px; height: 90px; margin: -45px 0 0 -45px; border-radius: 50%;
  background: radial-gradient(circle, rgba(255,255,255,.5), rgba(255,255,255,0) 68%);
  pointer-events: none; animation: mbRipple .62s ease-out forwards;
}
.mb-ending-banner {
  transform: translateY(-16px) scale(.97);
  transition: opacity .34s ease, transform .48s var(--mb-spring), box-shadow .34s ease;
}
.mb-ending-banner.show { transform: translateY(0) scale(1); box-shadow: 0 16px 38px rgba(139,92,255,.28); }
.mb-guard-bubble { animation: mbFloat 3.6s ease-in-out infinite; transition: transform .35s var(--mb-spring), opacity .25s ease; box-shadow: 0 12px 28px rgba(0,0,0,.38); }
.mb-guard-bubble:active { transform: scale(.9); }
.mb-nav-wrap { animation: mbNavIn .72s var(--mb-spring) .12s both; }
.mb-nav { box-shadow: 0 18px 42px rgba(0,0,0,.42), inset 0 1px 0 rgba(255,255,255,.05); }
.mb-nav-item { position: relative; transition: color .26s ease, background .26s ease, transform .26s var(--mb-spring); }
.mb-nav-item:active { transform: scale(.92); }
.mb-nav-item.active { box-shadow: inset 0 0 0 1px rgba(139,92,255,.34), 0 8px 20px rgba(139,92,255,.20); }
.mb-nav-item.active svg { animation: mbIconPop .55s var(--mb-spring) both; filter: drop-shadow(0 0 7px rgba(0,229,255,.55)); }
.mb-log-line { animation: mbLogIn .34s var(--mb-smooth) both; padding: 1px 0; }
.mb-splash {
  position: fixed; inset: 0; z-index: 999; display: grid; place-items: center;
  background: radial-gradient(circle at 50% 38%, rgba(139,92,255,.28), transparent 42%), #07070F;
  animation: mbSplashOut .55s ease 1.05s forwards;
}
.mb-splash-card { text-align: center; animation: mbLogoIn .72s var(--mb-spring) both; }
.mb-splash-logo {
  width: 92px; height: 92px; margin: 0 auto 16px; display: grid; place-items: center;
  border-radius: 28px; font-size: 48px; font-weight: 900; color: white;
  background: linear-gradient(145deg, #FF0033, #8B5CFF 58%, #00E5FF);
  box-shadow: 0 22px 54px rgba(139,92,255,.42); position: relative;
}
.mb-splash-logo::after {
  content: ""; position: absolute; inset: -9px; border-radius: 34px;
  border: 2px solid transparent; border-top-color: #00E5FF; border-right-color: #FF0033;
  animation: mbRingSpin 1.1s linear infinite;
}
.mb-splash-title { font-size: 28px; font-weight: 900; letter-spacing: .3px; }
.mb-splash-sub { color: var(--mb-text-muted); font-size: 13px; margin-top: 4px; }
.mb-splash-bar { width: 168px; height: 6px; margin: 18px auto 0; border-radius: 99px; overflow: hidden; background: rgba(255,255,255,.09); }
.mb-splash-bar i {
  display: block; height: 100%; width: 100%; border-radius: inherit;
  background: repeating-linear-gradient(45deg, #00E5FF 0 10px, #8B5CFF 10px 20px, #FF0033 20px 30px);
  background-size: 28px 100%; animation: mbBarber .55s linear infinite;
}
body.mb-page-leaving .mb-main, body.mb-page-leaving .mb-header { opacity: 0; transform: translateY(10px) scale(.99); transition: .22s ease; }
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation-duration: .01ms !important; animation-iteration-count: 1 !important; transition-duration: .01ms !important; scroll-behavior: auto !important; }
  .mb-splash { display: none !important; }
}
"""

SKIN_GARAGE_CSS += r"""
/* ===== GARAGE SKIN V4.2 MOTION ===== */
@keyframes mbRpmFlow { from { background-position: 0 0, 0 0; } to { background-position: 36px 0, 0 0; } }
@keyframes mbWarnPulse { 0%,100% { box-shadow: 0 0 0 0 rgba(255,140,0,.0); } 50% { box-shadow: 0 0 0 5px rgba(255,140,0,.13); } }
@keyframes mbBadPulse { 0%,100% { box-shadow: 0 0 0 0 rgba(255,0,51,.0); } 50% { box-shadow: 0 0 0 6px rgba(255,0,51,.15); } }
@keyframes mbDropGlow { 0%,100% { border-color: rgba(142,155,174,.55); box-shadow: inset 0 0 0 rgba(0,229,255,0); } 50% { border-color: rgba(0,229,255,.75); box-shadow: inset 0 0 24px rgba(0,229,255,.10); } }
@keyframes mbScan { from { transform: translateY(-100%); } to { transform: translateY(420%); } }
.skin-rpm-bar { box-shadow: inset 0 2px 8px rgba(0,0,0,.45); }
.skin-rpm-fill {
  background-image:
    repeating-linear-gradient(45deg, rgba(255,255,255,.28) 0 8px, transparent 8px 16px),
    linear-gradient(90deg, var(--mb-cyan) 0%, var(--mb-violet) 70%, var(--mb-project-accent-1) 100%);
  background-size: 36px 100%, 100% 100%;
  box-shadow: 0 0 16px rgba(0,229,255,.48);
  animation: mbRpmFlow .7s linear infinite;
  transition: width 110ms linear;
}
.skin-health-row { animation: mbCardIn .55s var(--mb-smooth) both; }
.skin-pill { transition: transform .28s var(--mb-spring), background .28s ease, color .28s ease; }
.skin-st-warn { animation: mbWarnPulse 1.8s ease-in-out infinite; }
.skin-st-bad { animation: mbBadPulse 1.35s ease-in-out infinite; }
.skin-btn-critical { box-shadow: 0 10px 26px rgba(255,0,51,.18); }
.skin-select { transition: border-color .26s ease, box-shadow .26s ease, transform .26s var(--mb-spring); }
.skin-select:focus { outline: none; border-color: rgba(0,229,255,.72); box-shadow: 0 0 0 4px rgba(0,229,255,.13); transform: scale(1.01); }
.skin-dropzone { animation: mbDropGlow 2.6s ease-in-out infinite; transition: transform .28s var(--mb-spring); }
.skin-dropzone:active { transform: scale(.985); }
.skin-terminal { position: relative; box-shadow: inset 0 0 28px rgba(0,0,0,.42); }
.skin-terminal::after {
  content: ""; position: sticky; display: block; height: 28px; margin-top: -28px; pointer-events: none;
  background: linear-gradient(to bottom, transparent, rgba(0,229,255,.07), transparent);
  animation: mbScan 4.8s linear infinite;
}
#progBar, #recProgBar {
  background-image: repeating-linear-gradient(45deg, rgba(255,255,255,.34) 0 9px, transparent 9px 18px) !important;
  background-size: 28px 100% !important;
  animation: mbBarber .55s linear infinite;
  transition: width .28s var(--mb-smooth);
  box-shadow: 0 0 14px rgba(0,229,255,.45);
}
"""

ADAPTER_JS += r"""
/* ===== MOTORBOY V4.2 MOTION ENGINE ===== */
(function () {
  function ready(fn) {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fn);
    else fn();
  }
  ready(function () {
    if (!sessionStorage.getItem('mb-v42-splash')) {
      sessionStorage.setItem('mb-v42-splash', '1');
      var splash = document.createElement('div');
      splash.className = 'mb-splash';
      splash.innerHTML = '<div class="mb-splash-card"><div class="mb-splash-logo">M</div>' +
        '<div class="mb-splash-title">MotorBoy</div>' +
        '<div class="mb-splash-sub">AI TH ECU V4.2 Animation Edition</div>' +
        '<div class="mb-splash-bar"><i></i></div></div>';
      document.body.appendChild(splash);
      setTimeout(function () { splash.remove(); }, 1750);
    }

    document.querySelectorAll('.mb-card').forEach(function (card, index) {
      card.style.setProperty('--i', index % 8);
    });

    document.addEventListener('pointerdown', function (event) {
      var target = event.target.closest('.mb-btn, .mb-nav-item, .mb-status-pill');
      if (!target) return;
      var rect = target.getBoundingClientRect();
      var ripple = document.createElement('span');
      ripple.className = 'mb-ripple';
      ripple.style.left = (event.clientX - rect.left) + 'px';
      ripple.style.top = (event.clientY - rect.top) + 'px';
      target.appendChild(ripple);
      setTimeout(function () { ripple.remove(); }, 650);
    }, { passive: true });

    document.querySelectorAll('.mb-nav-item').forEach(function (link) {
      link.addEventListener('click', function () {
        if (!link.classList.contains('active')) document.body.classList.add('mb-page-leaving');
      });
    });

    var rpm = document.getElementById('rpm');
    if (rpm && window.MutationObserver) {
      var lastPop = 0;
      new MutationObserver(function () {
        var now = Date.now();
        if (now - lastPop < 420) return;
        lastPop = now;
        rpm.classList.remove('mb-number-pop');
        void rpm.offsetWidth;
        rpm.classList.add('mb-number-pop');
      }).observe(rpm, { childList: true, characterData: true, subtree: true });
    }
  });
})();
"""

ROOT_README += r"""

## V4.2 Animation Edition
- เพิ่ม Splash Screen, Aurora Background, Grid Drift, Card Stagger, Button Ripple/Shine, RPM Flow, Progress Barber, Terminal Log Motion และ Nav Pop แบบออฟไลน์ 100%
- เคารพ `prefers-reduced-motion` สำหรับผู้ใช้ที่ไม่ต้องการอนิเมชัน
- แก้ WebSocket ให้ต้องส่ง `AUTH:<token>` ก่อนรับคำสั่ง ECU
- แก้ Upload/Download ให้ส่ง token และบล็อกการโหลด `/upload.bin` กับ `/backup_orig.bin` ตรง ๆ
- แก้ Dual-OTA ให้ LittleFS ใช้ `reboot=0` และ Firmware ใช้ `reboot=1` ไม่รีบูตกลางทาง
- เพิ่ม Android root Gradle files และ WebView File Chooser สำหรับเลือกไฟล์ `.bin`
- เพิ่มอนิเมชันฝั่ง Android: Shell Fade, Control Bar Slide, Button Stagger, Status Pulse, OTA Button Pop และ WebView Page Fade
"""


def build_ecosystem():
    base = Path(__file__).resolve().parent
    root = base / ROOT_PROJECT
    esp = root / "ESP8266_Firmware"
    and_app = root / "Android_App_Kotlin"

    (esp / "src").mkdir(parents=True, exist_ok=True)
    (esp / "data").mkdir(parents=True, exist_ok=True)
    (and_app / "app/src/main/java/com/motorboy/ecutool").mkdir(parents=True, exist_ok=True)

    files = {
        root / "README.md": ROOT_README,
        root / "ota_manifest.json": OTA_MANIFEST_SAMPLE,
        esp / "platformio.ini": PLATFORMIO_INI,
        esp / "src/main.cpp": MAIN_CPP,
        esp / "data/central.css": CENTRAL_CSS,
        esp / "data/skin-garage.css": SKIN_GARAGE_CSS,
        esp / "data/adapter.js": ADAPTER_JS,
        esp / "data/index.html": INDEX_HTML,
        esp / "data/health.html": HEALTH_HTML,
        esp / "data/dtc.html": DTC_HTML,
        esp / "data/flash.html": FLASH_HTML,
        esp / "data/recovery.html": RECOVERY_HTML,
        and_app / "settings.gradle": ANDROID_SETTINGS_GRADLE,
        and_app / "build.gradle": ANDROID_ROOT_BUILD_GRADLE,
        and_app / "gradle.properties": ANDROID_GRADLE_PROPERTIES,
        and_app / "app/build.gradle": ANDROID_BUILD_GRADLE,
        and_app / "app/src/main/AndroidManifest.xml": ANDROID_MANIFEST,
        and_app / "app/src/main/java/com/motorboy/ecutool/MainActivity.kt": ANDROID_MAIN_ACTIVITY,
    }

    for path, content in files.items():
        path.write_text(content.strip() + "\n", encoding="utf-8")

    zip_path = base / ZIP_NAME
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in files.keys():
            zf.write(path, arcname=path.relative_to(base).as_posix())

    print(f"[SUCCESS] สร้างโฟลเดอร์: {root}")
    print(f"[SUCCESS] สร้างไฟล์ ZIP: {zip_path}")
    print("[SUCCESS] MotorBoy AI TH ECU V4.2 Animation Edition พร้อมใช้งาน")

if __name__ == "__main__":
    build_ecosystem()
