// MotorBoy ECU Ecosystem - ESP8266 firmware
// Home Wi-Fi station + UDP discovery + app-exclusive HTTP API + Honda K-Line + Flash engine + OTA.
// Like a smart-home device: first setup uses a temporary "MB-SETUP" AP; after that the box joins the router.
#include <Arduino.h>
#include <math.h>
#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>
#include <WiFiUdp.h>
#include <LittleFS.h>
#include <Updater.h>
#include <ArduinoJson.h>

#include "config.h"
#include "kline.h"
#include "checksum.h"
#include "livemap.h"
#include "ecu_flash.h"
#include "box_mode.h"
#include "provision.h"

extern "C" uint32_t _FS_start;
extern "C" uint32_t _FS_end;

static ESP8266WebServer server(80);
static KLine kline;
static FlashJob job(kline);
static live::Data liveData;

void (*FlashJob::hook)() = nullptr;
bool (*FlashJob::batteryHook)() = nullptr;

static bool ecuConnected = false;

// Demo build (-D MB_DEMO): see demoPoll() and the MB_DEMO blocks below.
static const char* const DEMO_MSG = "โหมดจำลอง (DEMO): ไม่รองรับการอ่าน/เขียน ECU จริง";
static bool demoBuild() {
#ifdef MB_DEMO
  return true;
#else
  return false;
#endif
}

static bool liveOn = false;
static uint8_t ecuId[16];
static size_t ecuIdLen = 0;
static uint32_t rebootAt = 0;
static uint32_t lastPoll = 0;
static uint8_t pollTurn = 0;
static uint8_t failStreak = 0;

static File uploadFile;
static bool uploadOk = false;
static String uploadErr;
static bool otaOk = false;
static bool otaActive = false;  // between the start and the end of a /update upload (box mode Ota)
static String otaErr;
static bool otaFs = false;

// ------------------------------------------------------------------ security
// The token exists only in the EEPROM record. Before setup there is no token, so nothing matches.
static bool tokenEquals(const String& v) {
  if (!prov::ready) return false;
  const String& t = prov::cur.token;
  if (v.length() != t.length()) return false;
  uint8_t d = 0;
  for (size_t i = 0; i < t.length(); i++) d |= (uint8_t)(v[i] ^ t[i]);
  return d == 0;
}

// Only the MotorBoy app can call the API: it must send the app header.
// No URL token and no alternate header. A browser cannot reach the API or the UI.
static bool authorized() {
  return server.hasHeader("X-MotorBoy-App") && tokenEquals(server.header("X-MotorBoy-App"));
}

static void deny() {
  server.sendHeader("Cache-Control", "no-store");
  server.send(403, "text/plain; charset=utf-8", "403 Forbidden");
}

static void sendJson(JsonDocument& doc, int code = 200) {
  String out;
  serializeJson(doc, out);
  server.sendHeader("Cache-Control", "no-store");
  server.send(code, "application/json; charset=utf-8", out);
}

static void sendErr(int code, const String& msg);

// Every command handler asks the box mode table first (include/box_mode.h, docs/BOX_MODES.md).
static box::Mode boxMode() { return box::modeOf(job, otaActive); }
static bool gate(box::Cmd c) {
  box::Mode m = boxMode();
  if (box::allowed(m, c)) return true;
  sendErr(409, box::reason(m, c));
  return false;
}

static void sendErr(int code, const String& msg) {
  StaticJsonDocument<256> d;
  d["ok"] = false;
  d["error"] = msg;
  sendJson(d, code);
}

static void sendOk() {
  StaticJsonDocument<64> d;
  d["ok"] = true;
  sendJson(d);
}

typedef void (*Handler)();
static void route(const char* uri, HTTPMethod m, Handler fn) {
  server.on(uri, m, [fn]() {
    if (!authorized()) return deny();
    fn();
  });
}

// ------------------------------------------------------------------ helpers
static const char* mimeOf(const String& p) {
  if (p.endsWith(".html")) return "text/html; charset=utf-8";
  if (p.endsWith(".css")) return "text/css; charset=utf-8";
  if (p.endsWith(".js")) return "application/javascript; charset=utf-8";
  if (p.endsWith(".json")) return "application/json; charset=utf-8";
  if (p.endsWith(".svg")) return "image/svg+xml";
  if (p.endsWith(".png")) return "image/png";
  if (p.endsWith(".ico")) return "image/x-icon";
  return "application/octet-stream";
}

static size_t fileSize(const char* p) {
  File f = LittleFS.open(p, "r");
  if (!f) return 0;
  size_t s = f.size();
  f.close();
  return s;
}

static bool batteryAllowsFlash(String& why) {
  if (!ecuConnected) { why = "ยังไม่ได้เชื่อมต่อ ECU"; return false; }
  if (millis() - kline.stats.lastOkMs > 5000) { why = "ไม่มีข้อมูลสดล่าสุดจาก ECU"; return false; }
  if (!liveData.has[live::BAT]) { why = "ยังไม่ทราบแรงดันแบตเตอรี่"; return false; }
  if (liveData.val[live::BAT] <= cfg::BAT_CRIT_V) { why = "แบตเตอรี่วิกฤต ห้ามแฟลช"; return false; }
  return true;
}

static void serveIdle() { server.handleClient(); }

// H2: during a flash job livePoll() is paused, so take a fresh battery reading on demand.
// Returns false when the reading is missing or at/below BAT_CRIT_V.
static bool jobBatteryOk() {
  uint8_t buf[96];
  size_t n = 0;
  if (!kline.readTable(cfg::TABLE_ENGINE, buf, n)) return false;
  liveData.decode(cfg::TABLE_ENGINE, buf, n);
  return liveData.has[live::BAT] && liveData.val[live::BAT] > cfg::BAT_CRIT_V;
}

// ------------------------------------------------------------------ static files
static void handleStatic() {
  if (!authorized()) return deny();
  String p = server.uri();
  if (p.endsWith("/")) p += "index.html";
  if (p.indexOf("..") >= 0 || p.endsWith(".bin") || p == cfg::F_MAP) {
    server.send(404, "text/plain", "Not found");
    return;
  }
  File f = LittleFS.open(p, "r");
  if (!f || f.isDirectory()) {
    server.send(404, "text/plain", "Not found");
    return;
  }
  server.sendHeader("Cache-Control", "no-store");
  server.streamFile(f, mimeOf(p));
  f.close();
}

// ------------------------------------------------------------------ API
static void apiStatus() {
  DynamicJsonDocument d(1536);
  d["ver"] = MOTORBOY_VERSION;
  d["demo"] = demoBuild();
  d["uptime"] = millis() / 1000;
  d["heap"] = ESP.getFreeHeap();
  d["now"] = millis();
  JsonObject l = d.createNestedObject("link");
  l["ecu"] = ecuConnected;
  l["rtt"] = kline.stats.lastRtt;
  l["age"] = kline.stats.lastOkMs ? millis() - kline.stats.lastOkMs : 99999;
  l["ok"] = kline.stats.ok;
  l["err"] = kline.stats.err;
  l["live"] = liveOn;
  char idHex[40] = "";
  for (size_t i = 0; i < ecuIdLen; i++) sprintf(idHex + i * 2, "%02X", ecuId[i]);
  l["id"] = idHex;
  box::Mode bm = boxMode();
  d["mode"] = box::modeName(bm);
  JsonArray al = d.createNestedArray("allowed");
  for (uint8_t c = 0; c < box::CMD_COUNT; c++)
    if (box::allowed(bm, (box::Cmd)c)) al.add(box::cmdName((box::Cmd)c));
  JsonObject j = d.createNestedObject("job");
  j["kind"] = job.kindName();
  j["state"] = job.stateName();
  j["stage"] = job.stage;
  j["resumable"] = job.resumable();
  j["resumeAt"] = job.resumeAt();
  j["pct"] = job.pct();
  j["done"] = job.done;
  j["total"] = job.total;
  j["msg"] = job.msg;
  JsonObject f = d.createNestedObject("files");
  f["upload"] = fileSize(cfg::F_UPLOAD);
  f["dump"] = fileSize(cfg::F_DUMP);
  f["backup"] = fileSize(cfg::F_BACKUP);
  FSInfo fi;
  LittleFS.info(fi);
  f["free"] = fi.totalBytes - fi.usedBytes;
  sendJson(d);
}

static void apiLive() {
  DynamicJsonDocument d(1536);
  uint32_t since = server.arg("since").toInt();
  d["now"] = millis();
  d["seq"] = kline.stats.seq;
  d["rtt"] = kline.stats.lastRtt;
  d["age"] = kline.stats.lastOkMs ? millis() - kline.stats.lastOkMs : 99999;
  d["ecu"] = ecuConnected;
  for (uint8_t i = 0; i < live::N; i++) {
    if (liveData.has[i]) d[live::KEYS[i]] = liveData.val[i];
  }
  Beat b[KLine::RING];
  uint8_t c = kline.beatsSince(since, b, KLine::RING);
  JsonArray arr = d.createNestedArray("beats");
  for (uint8_t i = 0; i < c; i++) {
    JsonArray x = arr.createNestedArray();
    x.add(b[i].t);
    x.add(b[i].rtt);
  }
  sendJson(d);
}

static void apiConnect() {
  if (!gate(box::Cmd::Connect)) return;
  liveOn = false;
#ifdef MB_DEMO
  ecuConnected = true;
#else
  ecuConnected = kline.initEcu(ecuId, ecuIdLen);
#endif
  if (!ecuConnected) return sendErr(503, "ECU ไม่ตอบรับ ตรวจสายและสวิตช์กุญแจ");
  failStreak = 0;
  liveOn = true;
  sendOk();
}

static void apiLiveMode() {
  if (server.arg("on") != "1") { liveOn = false; return sendOk(); }  // turning live off is always safe
  if (!gate(box::Cmd::Live)) return;
  liveOn = ecuConnected;
  sendOk();
}

static void apiDtc() {
#ifdef MB_DEMO
  return sendErr(501, DEMO_MSG);
#endif
  if (!gate(box::Cmd::DtcRead)) return;
  if (!ecuConnected) return sendErr(503, "ยังไม่ได้เชื่อมต่อ ECU");
  uint8_t out[64];
  size_t n = 0;
  const uint8_t d0[1] = {0x00};
  bool wasLive = liveOn;
  liveOn = false;
  bool ok = kline.request(cfg::CMD_DTC_READ, d0, 1, out, n, 300);
  liveOn = wasLive;
  if (!ok || n < 2 || out[0] != cfg::CMD_DTC_READ) return sendErr(502, "อ่าน DTC ไม่สำเร็จ");
  DynamicJsonDocument doc(768);
  doc["ok"] = true;
  JsonArray codes = doc.createNestedArray("codes");
  for (size_t i = 2; i + 1 < n; i += 2) {
    if (out[i] == 0) break;
    JsonObject c = codes.createNestedObject();
    c["code"] = out[i];
    c["active"] = out[i + 1] != 0;
  }
  sendJson(doc);
}

static void apiDtcClear() {
#ifdef MB_DEMO
  return sendErr(501, DEMO_MSG);
#endif
  if (!gate(box::Cmd::DtcClear)) return;
  if (!ecuConnected) return sendErr(503, "ยังไม่ได้เชื่อมต่อ ECU");
  uint8_t out[16];
  size_t n = 0;
  const uint8_t d0[1] = {0x00};
  bool wasLive = liveOn;
  liveOn = false;
  bool ok = kline.request(cfg::CMD_DTC_CLEAR, d0, 1, out, n, 400);
  liveOn = wasLive;
  if (!ok) return sendErr(502, "ลบ DTC ไม่สำเร็จ");
  sendOk();
}

static void apiChecksum() {
  String mode = server.arg("mode");
  if (!gate(mode == "fix" ? box::Cmd::ChecksumFix : box::Cmd::Checksum)) return;
  String a = server.arg("algo");
  ck::Algo algo = a == "16" ? ck::SUM16 : (a == "32" ? ck::SUM32 : ck::AUTO);
  ck::Report r;
  bool ok = (mode == "fix") ? ck::fix(cfg::F_UPLOAD, algo, r) : ck::analyze(cfg::F_UPLOAD, r);
  if (!ok || !r.exists) return sendErr(404, "ยังไม่ได้เลือกไฟล์");
  DynamicJsonDocument d(384);
  d["ok"] = true;
  d["size"] = r.size;
  d["sizeKB"] = r.size / 1024;
  d["sizeOk"] = r.sizeOk;
  d["valid"] = r.valid;
  d["valid16"] = r.valid16;
  d["valid32"] = r.valid32;
  d["algo"] = r.algo == ck::SUM32 ? "SUM32" : (r.algo == ck::SUM16 ? "SUM16" : "none");
  d["fixed"] = r.fixed;
  d["stored"] = r.stored;
  sendJson(d);
}

static void apiDumpStart() {
#ifdef MB_DEMO
  return sendErr(501, DEMO_MSG);
#endif
  if (!gate(box::Cmd::DumpStart)) return;
  String err;
  if (!ecuConnected) return sendErr(503, "ยังไม่ได้เชื่อมต่อ ECU");
  liveOn = false;
  if (!job.startDump(err)) return sendErr(409, err);
  sendOk();
}

static void apiFlashStart() {
#ifdef MB_DEMO
  return sendErr(501, DEMO_MSG);
#endif
  if (!gate(box::Cmd::FlashStart)) return;
  if (!cfg::FLASH_WRITE_ENABLED) return sendErr(403, "การเขียน ECU ถูกล็อก (ยังไม่ทดสอบบนโต๊ะกับกล่องจริง)");
  String err;
  bool rec = server.arg("recovery") == "1";
  if (!batteryAllowsFlash(err)) return sendErr(412, err);
  liveOn = false;
  if (!job.startFlash(rec, err)) return sendErr(409, err);
  sendOk();
}

// Continue a write that failed mid-way (same gates as WRITE: demo off, write gate open, battery OK).
static void apiFlashResume() {
#ifdef MB_DEMO
  return sendErr(501, DEMO_MSG);
#endif
  if (!gate(box::Cmd::FlashResume)) return;
  if (!cfg::FLASH_WRITE_ENABLED) return sendErr(403, "การเขียน ECU ถูกล็อก (ยังไม่ทดสอบบนโต๊ะกับกล่องจริง)");
  String err;
  if (!batteryAllowsFlash(err)) return sendErr(412, err);
  liveOn = false;
  if (!job.startResume(err)) return sendErr(409, err);
  sendOk();
}

// Clears a finished job from the status. Does not touch the ECU; a resumable write stays resumable.
static void apiJobDismiss() {
  if (!gate(box::Cmd::Dismiss)) return;
  String err;
  if (!job.dismiss(err)) return sendErr(409, err);
  sendOk();
}

static void apiAbort() {
  if (!gate(box::Cmd::Abort)) return;
  if (!job.abort())
    return sendErr(409, "กำลังเข้าโหมดแฟลช/ลบ/เขียน/ตรวจสอบ ห้ามยกเลิกกลางคัน (ECU อาจค้าง) รอให้จบงาน");
  sendOk();
}

static void apiDownload() {
  if (!gate(box::Cmd::Download)) return;
  String w = server.arg("f");
  const char* p = w == "dump" ? cfg::F_DUMP : (w == "backup" ? cfg::F_BACKUP : (w == "upload" ? cfg::F_UPLOAD : nullptr));
  if (!p) return sendErr(400, "ไม่รู้จักไฟล์");
  File f = LittleFS.open(p, "r");
  if (!f) return sendErr(404, "ไม่พบไฟล์");
  String name = String("motorboy_") + w + ".bin";
  server.sendHeader("Content-Disposition", "attachment; filename=\"" + name + "\"");
  server.sendHeader("Cache-Control", "no-store");
  server.streamFile(f, "application/octet-stream");
  f.close();
}

static void apiMapGet() {
  DynamicJsonDocument d(1536);
  liveData.toJson(d.to<JsonObject>());
  sendJson(d);
}

static void apiMapSet() {
  if (!gate(box::Cmd::MapSet)) return;
  DynamicJsonDocument d(1536);
  if (deserializeJson(d, server.arg("plain")) != DeserializationError::Ok) return sendErr(400, "JSON ไม่ถูกต้อง");
  liveData.apply(d.as<JsonObjectConst>());
  if (!liveData.save()) return sendErr(500, "บันทึกไม่สำเร็จ");
  sendOk();
}

// BIN upload (multipart) -> /upload.bin
static void uploadDone() {
  if (!authorized()) return deny();
  if (!uploadOk) return sendErr(400, uploadErr.length() ? uploadErr : "อัปโหลดล้มเหลว");
  DynamicJsonDocument d(192);
  d["ok"] = true;
  d["size"] = fileSize(cfg::F_UPLOAD);
  d["sizeKB"] = fileSize(cfg::F_UPLOAD) / 1024;
  sendJson(d);
}

static void uploadData() {
  HTTPUpload& up = server.upload();
  if (up.status == UPLOAD_FILE_START) {
    uploadOk = false;
    uploadErr = "";
    if (!authorized()) { uploadErr = "forbidden"; return; }
    if (!box::allowed(boxMode(), box::Cmd::Upload)) { uploadErr = box::reason(boxMode(), box::Cmd::Upload); return; }
    uploadFile = LittleFS.open(cfg::F_UPLOAD, "w");
    if (!uploadFile) uploadErr = "เปิดไฟล์ไม่ได้";
    else uploadOk = true;
  } else if (up.status == UPLOAD_FILE_WRITE) {
    if (uploadOk && uploadFile) {
      if (uploadFile.write(up.buf, up.currentSize) != up.currentSize) {
        uploadOk = false;
        uploadErr = "พื้นที่ไม่พอ";
      }
    }
  } else if (up.status == UPLOAD_FILE_END) {
    if (uploadFile) uploadFile.close();
    if (uploadOk && !ck::sizeSupported(fileSize(cfg::F_UPLOAD))) {
      uploadOk = false;
      uploadErr = "ขนาดไฟล์ไม่รองรับ (รองรับ 32/48/64/96/128/192/256/384 KB)";
      LittleFS.remove(cfg::F_UPLOAD);
    }
  } else if (up.status == UPLOAD_FILE_ABORTED) {
    if (uploadFile) uploadFile.close();
    LittleFS.remove(cfg::F_UPLOAD);
    uploadOk = false;
  }
}

// ------------------------------------------------------------------ OTA (/update)
// multipart field name "firmware" -> sketch, "filesystem" -> LittleFS image
static void otaDone() {
  otaActive = false;
  if (!authorized()) return deny();
  bool ok = otaOk && !Update.hasError();
  if (ok) {
    StaticJsonDocument<96> d;
    d["ok"] = true;
    d["target"] = otaFs ? "filesystem" : "firmware";
    d["reboot"] = true;
    sendJson(d);
    rebootAt = millis() + 900;
  } else {
    sendErr(500, otaErr.length() ? otaErr : String("OTA ล้มเหลว"));
    if (!otaFs) rebootAt = 0;
  }
}

static void otaData() {
  HTTPUpload& up = server.upload();
  if (up.status == UPLOAD_FILE_START) {
    otaOk = false;
    otaErr = "";
    if (!authorized()) { otaErr = "forbidden"; return; }
    if (!box::allowed(boxMode(), box::Cmd::Ota)) { otaErr = box::reason(boxMode(), box::Cmd::Ota); return; }
    otaActive = true;  // cleared in otaDone (also after an aborted upload)
    otaFs = (up.name == "filesystem");
    Update.runAsync(true);
    bool begun;
    if (otaFs) {
      size_t fsSize = (size_t)&_FS_end - (size_t)&_FS_start;
      LittleFS.end();
      begun = Update.begin(fsSize, U_FS);
    } else {
      size_t maxSketch = (ESP.getFreeSketchSpace() - 0x1000) & 0xFFFFF000;
      begun = Update.begin(maxSketch, U_FLASH);
    }
    if (!begun) otaErr = Update.getErrorString();
    else otaOk = true;
  } else if (up.status == UPLOAD_FILE_WRITE) {
    if (otaOk && Update.write(up.buf, up.currentSize) != up.currentSize) {
      otaOk = false;
      otaErr = Update.getErrorString();
    }
  } else if (up.status == UPLOAD_FILE_END) {
    if (otaOk && !Update.end(true)) {
      otaOk = false;
      otaErr = Update.getErrorString();
    }
    if (!otaOk && otaFs) rebootAt = millis() + 900;  // FS was unmounted: restart to recover
  } else if (up.status == UPLOAD_FILE_ABORTED) {
    otaActive = false;
    Update.end();
    otaOk = false;
    otaErr = "aborted";
    if (otaFs) rebootAt = millis() + 900;
  }
}

// ------------------------------------------------------------------ live polling
// Demo build (-D MB_DEMO): no K-Line. Values sweep slowly so the UI and the app can be
// checked end to end (setup, live data, OTA) without a car. Flash/DTC are refused.
#ifdef MB_DEMO
static void demoPoll() {
  float ph = (millis() % 20000) / 20000.0f * 6.2831853f;
  float s = sinf(ph);
  liveData.val[live::RPM] = 1500.0f + 900.0f * s;
  liveData.val[live::TPS] = 15.0f + 10.0f * (s + 1.0f) / 2.0f;
  liveData.val[live::BAT] = 13.9f + 0.2f * sinf(ph * 3.0f);
  liveData.val[live::ECT] = 88.0f + 4.0f * s;
  liveData.val[live::O2] = 0.45f + 0.4f * s;
  liveData.val[live::IGN] = 14.0f + 6.0f * s;
  liveData.val[live::INJ] = 2.5f + 1.0f * s;
  for (int i = 0; i < live::N; i++) liveData.has[i] = true;
}
#endif

static void livePoll() {
  if (!ecuConnected || !liveOn) return;
  uint32_t now = millis();
  if (now - lastPoll < 110) return;
  lastPoll = now;
#ifdef MB_DEMO
  demoPoll();
  return;
#endif
  uint8_t tbl = (pollTurn++ & 1) ? cfg::TABLE_O2_IGN : cfg::TABLE_ENGINE;
  uint8_t buf[96];
  size_t n = 0;
  if (kline.readTable(tbl, buf, n)) {
    liveData.decode(tbl, buf, n);
    failStreak = 0;
  } else if (++failStreak >= 8) {
    ecuConnected = false;
    liveOn = false;
  }
}

// ------------------------------------------------------------------ setup / loop
// Before setup: open "MB-SETUP" AP (only /api/setup works). After setup: station on the home
// router (SSID/password given in the app). The box has no AP afterwards; it reconnects by itself.
static void setupWifi() {
  WiFi.persistent(false);
  if (prov::ready) {
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    WiFi.begin(prov::cur.ssid.c_str(), prov::cur.pass.c_str());
  } else {
    WiFi.mode(WIFI_AP);
    WiFi.softAPConfig(IPAddress(192, 168, 4, 1), IPAddress(192, 168, 4, 1), IPAddress(255, 255, 255, 0));
    WiFi.softAP(prov::kSetupSsid, nullptr, cfg::WIFI_CHANNEL, false, cfg::WIFI_MAX_CLIENTS);
  }
}

// ------------------------------------------------------------------ UDP discovery (no token)
// The app broadcasts "MOTORBOY?" on the home LAN; the box answers "MOTORBOY {json}" with its
// name, version, setup state and IP. No secret is sent here.
static WiFiUDP disco;
static const uint16_t DISCO_PORT = 47808;

static void discoveryPoll() {
  int n = disco.parsePacket();
  if (n <= 0) return;
  char buf[24] = {0};
  disco.read(buf, n < 23 ? n : 23);
  if (strncmp(buf, "MOTORBOY?", 9) != 0) return;
  String reply = String("MOTORBOY {\"name\":\"MotorBoy\",\"ver\":\"") + MOTORBOY_VERSION +
                 "\",\"provisioned\":" + (prov::ready ? "true" : "false") +
                 ",\"ip\":\"" + WiFi.localIP().toString() + "\"}";
  disco.beginPacket(disco.remoteIP(), disco.remotePort());
  disco.write(reinterpret_cast<const uint8_t*>(reply.c_str()), reply.length());
  disco.endPacket();
}

// ------------------------------------------------------------------ first-time setup (no token yet)
static uint8_t setupFails = 0;  // wrong codes since boot; 5 wrong codes lock setup until restart

static void apiSetupStatus() {
  DynamicJsonDocument d(128);
  d["provisioned"] = prov::ready;
  d["setupPending"] = prov::setupPending();
  sendJson(d);
}

static void apiSetup() {
  if (prov::ready) return sendErr(409, "เครื่องถูกตั้งค่าแล้ว");
  if (!prov::setupPending()) return sendErr(409, "ไม่มีรายการตั้งค่าที่รอดำเนินการ");
  if (setupFails >= 5) return sendErr(429, "ใส่รหัสผิดเกินกำหนด รีสตาร์ทกล่องแล้วลองใหม่");
  StaticJsonDocument<384> in;
  if (deserializeJson(in, server.arg("plain")) || !in.containsKey("code") ||
      !in.containsKey("wifiSsid") || !in.containsKey("wifiPass")) {
    return sendErr(400, "ข้อมูลไม่ถูกต้อง");
  }
  String code = in["code"].as<String>();
  if (!prov::codeMatches(code)) {
    setupFails++;
    return sendErr(403, "รหัสตั้งค่าไม่ถูกต้อง");
  }
  prov::Secrets s;
  s.ssid = in["wifiSsid"].as<String>();
  s.pass = in["wifiPass"].as<String>();
  s.token = prov::newToken();
  s.code = prov::wantedCode();  // kept in EEPROM so a factory reset can reopen setup
  if (s.ssid.length() == 0 || s.ssid.length() > 32) return sendErr(400, "ชื่อ Wi-Fi ไม่ถูกต้อง");
  if (s.pass.length() < 8 || s.pass.length() > 63) return sendErr(400, "รหัส Wi-Fi ต้องมี 8-63 ตัวอักษร");
  if (!prov::saveSecrets(s)) return sendErr(500, "บันทึกค่าไม่สำเร็จ");
  LittleFS.remove(prov::kSetupFile);
  DynamicJsonDocument d(128);  // the Wi-Fi password is never echoed back
  d["ok"] = true;
  d["token"] = s.token;
  sendJson(d);
  rebootAt = millis() + 900;  // restart so the AP comes up with the new secrets
}

// ------------------------------------------------------------------ factory reset button
// The FLASH button on NodeMCU / D1 mini is GPIO0. Holding it for 5 s while the box is set up wipes
// the home Wi-Fi and token and reboots into MB-SETUP. GPIO0 is not used by the K-Line or the wiring.
static const uint8_t RESET_PIN = 0;
static const uint32_t RESET_HOLD_MS = 5000;
static uint32_t resetPressedAt = 0;

static void factoryResetPoll() {
  if (!prov::ready || job.busy()) { resetPressedAt = 0; return; }
  if (digitalRead(RESET_PIN) != LOW) { resetPressedAt = 0; return; }
  if (!resetPressedAt) { resetPressedAt = millis(); return; }
  if (millis() - resetPressedAt < RESET_HOLD_MS) return;
  resetPressedAt = 0;
  if (prov::factoryReset()) {
    Serial1.println("factory reset: back to MB-SETUP");
    rebootAt = millis() + 900;
  }
}

void setup() {
  Serial1.begin(115200);  // debug on GPIO2 (UART0 is used by K-Line)
  Serial1.printf("\nMotorBoy ECU %s\n", MOTORBOY_VERSION);
  if (!LittleFS.begin()) {
    LittleFS.format();
    LittleFS.begin();
  }
  prov::loadSecrets();
  liveData.load();
  setupWifi();
  disco.begin(DISCO_PORT);
  pinMode(RESET_PIN, INPUT_PULLUP);
  kline.begin();
  FlashJob::hook = serveIdle;
  FlashJob::batteryHook = jobBatteryOk;

  server.collectHeaders("X-MotorBoy-App");
  server.on("/api/setup/status", HTTP_GET, apiSetupStatus);  // no token: needed before setup
  server.on("/api/setup", HTTP_POST, apiSetup);

  route("/api/status", HTTP_GET, apiStatus);
  route("/api/live", HTTP_GET, apiLive);
  route("/api/connect", HTTP_POST, apiConnect);
  route("/api/livemode", HTTP_POST, apiLiveMode);
  route("/api/dtc", HTTP_GET, apiDtc);
  route("/api/dtc/clear", HTTP_POST, apiDtcClear);
  route("/api/checksum", HTTP_POST, apiChecksum);
  route("/api/dump/start", HTTP_POST, apiDumpStart);
  route("/api/flash/start", HTTP_POST, apiFlashStart);
  route("/api/abort", HTTP_POST, apiAbort);
  route("/api/flash/resume", HTTP_POST, apiFlashResume);
  route("/api/job/dismiss", HTTP_POST, apiJobDismiss);
  route("/api/download", HTTP_GET, apiDownload);
  route("/api/map", HTTP_GET, apiMapGet);
  route("/api/map", HTTP_POST, apiMapSet);
  server.on("/api/upload", HTTP_POST, uploadDone, uploadData);
  server.on("/update", HTTP_POST, otaDone, otaData);
  server.onNotFound(handleStatic);
  server.begin();
}

void loop() {
  server.handleClient();
  discoveryPoll();
  factoryResetPoll();
  job.step();
  if (!job.busy()) livePoll();
  if (rebootAt && (int32_t)(millis() - rebootAt) >= 0) {
    delay(50);
    ESP.restart();
  }
}
