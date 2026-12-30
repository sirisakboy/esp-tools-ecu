// MotorBoy ECU Ecosystem - ESP8266 firmware
// Hidden-SSID AP + app-exclusive HTTP API + Honda K-Line + Flash engine + dual OTA.
#include <Arduino.h>
#include <math.h>
#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>
#include <ESP8266mDNS.h>
#include <LittleFS.h>
#include <Updater.h>
#include <ArduinoJson.h>

#include "config.h"
#include "kline.h"
#include "checksum.h"
#include "livemap.h"
#include "ecu_flash.h"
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
static bool mdnsUp = false;  // mDNS "motorboy-<id>.local" advertised once the STA link is up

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
  d["ver"] = cfg::versionString();
  d["demo"] = demoBuild();
  d["uptime"] = millis() / 1000;
  d["heap"] = ESP.getFreeHeap();
  d["now"] = millis();
  JsonObject w = d.createNestedObject("wifi");
  w["mode"] = prov::modeName(prov::cur.wifiMode);
  JsonObject wAp = w.createNestedObject("ap");
  wAp["ssid"] = prov::cur.apSsid;
  wAp["hidden"] = prov::cur.apHidden;
  wAp["ip"] = WiFi.softAPIP().toString();
  JsonObject wSta = w.createNestedObject("sta");
  wSta["ssid"] = prov::cur.staSsid;
  wSta["connected"] = WiFi.status() == WL_CONNECTED;
  wSta["ip"] = WiFi.localIP().toString();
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
  JsonObject j = d.createNestedObject("job");
  j["kind"] = job.kindName();
  j["state"] = job.stateName();
  j["stage"] = job.stage;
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
  if (job.busy()) return sendErr(409, "กำลังทำงานแฟลชอยู่");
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
  liveOn = server.arg("on") == "1" && ecuConnected;
  sendOk();
}

static void apiDtc() {
#ifdef MB_DEMO
  return sendErr(501, DEMO_MSG);
#endif
  if (job.busy()) return sendErr(409, "กำลังทำงานแฟลชอยู่");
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
  if (job.busy()) return sendErr(409, "กำลังทำงานแฟลชอยู่");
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
  if (job.busy()) return sendErr(409, "กำลังทำงานแฟลชอยู่");
  String mode = server.arg("mode");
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
  String err;
  bool rec = server.arg("recovery") == "1";
  if (!batteryAllowsFlash(err)) return sendErr(412, err);
  liveOn = false;
  if (!job.startFlash(rec, err)) return sendErr(409, err);
  sendOk();
}

static void apiAbort() {
  job.abort();
  sendOk();
}

static void apiDownload() {
  if (job.busy()) return sendErr(409, "กำลังทำงานแฟลชอยู่");  // file is being written mid-job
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
    if (job.busy()) { uploadErr = "กำลังทำงานแฟลชอยู่"; return; }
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
    if (job.busy()) { otaErr = "กำลังทำงานแฟลชอยู่"; return; }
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

// ------------------------------------------------------------------ OTG provisioning / service
// UART0 stays on the USB pins until the K-Line transport takes it over (Serial.swap()).
// A factory device (nothing in EEPROM) waits here forever: first-time setup is ONLY possible
// through the USB port from the app (OTG). A provisioned device opens a short service window
// at every boot so the app can reconfigure Wi-Fi or factory-reset with the current token.
// Protocol: one JSON per line, see PROVISIONING_OTG.md at the repo root.
static String otgBuf;

static void otgSendDoc(JsonDocument& d) {
  String s;
  serializeJson(d, s);
  Serial.print(s);
  Serial.print('\n');
  Serial.flush();
}

static void otgErr(const char* msg) {
  StaticJsonDocument<160> d;
  d["ok"] = false;
  d["error"] = msg;
  otgSendDoc(d);
}

static void otgEvt(const char* evt) {
  StaticJsonDocument<192> d;
  d["evt"] = evt;
  d["proto"] = cfg::OTG_PROTO;
  d["ver"] = cfg::versionString();
  d["state"] = prov::ready ? "provisioned" : "unprovisioned";
  otgSendDoc(d);
}

// true when a complete line is available in `line`
static bool otgPollLine(String& line) {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      line = otgBuf;
      otgBuf = "";
      line.trim();
      if (line.length()) return true;
      continue;
    }
    if (otgBuf.length() < 600) otgBuf += c;
  }
  return false;
}

static void otgFillStatus(StaticJsonDocument<768>& d) {
  d["ok"] = true;
  d["proto"] = cfg::OTG_PROTO;
  d["ver"] = cfg::versionString();
  d["state"] = prov::ready ? "provisioned" : "unprovisioned";
  d["mode"] = prov::modeName(prov::cur.wifiMode);
  JsonObject ap = d.createNestedObject("ap");
  ap["ssid"] = prov::cur.apSsid;
  ap["hidden"] = prov::cur.apHidden;
  ap["ip"] = "192.168.4.1";
  JsonObject st = d.createNestedObject("sta");
  st["ssid"] = prov::cur.staSsid;
}

static void otgHandleLine(const String& line) {
  StaticJsonDocument<768> in;
  if (deserializeJson(in, line) != DeserializationError::Ok) return otgErr("JSON ไม่ถูกต้อง");
  const char* cmd = in["cmd"] | "";

  if (!strcmp(cmd, "otg") || !strcmp(cmd, "ping") || !strcmp(cmd, "status")) {
    StaticJsonDocument<768> d;
    otgFillStatus(d);
    if (strcmp(cmd, "status") != 0) d["evt"] = "otg";
    otgSendDoc(d);
    return;
  }

  if (!strcmp(cmd, "scan")) {
    // the box searches for the user's Wi-Fi: the app shows the list to pick from
    WiFi.mode(WIFI_STA);
    WiFi.scanNetworks(true, true);
    uint32_t t0 = millis();
    int32_t n = WiFi.scanComplete();
    while (n == WIFI_SCAN_RUNNING && millis() - t0 < cfg::SCAN_TIMEOUT_MS) {
      delay(10);
      n = WiFi.scanComplete();
    }
    WiFi.scanDelete();
    if (n < 0) return otgErr("สแกน Wi-Fi ไม่สำเร็จ");
    DynamicJsonDocument d(2048);
    d["ok"] = true;
    JsonArray arr = d.createNestedArray("networks");
    for (int32_t i = 0; i < n && i < (int32_t)cfg::SCAN_MAX; i++) {
      JsonObject net = arr.createNestedObject();
      net["ssid"] = WiFi.SSID((uint8_t)i);
      net["rssi"] = WiFi.RSSI((uint8_t)i);
      net["ch"] = WiFi.channel((uint8_t)i);
      net["auth"] = WiFi.encryptionType((uint8_t)i) != ENC_TYPE_NONE;
    }
    otgSendDoc(d);
    return;
  }

  if (!strcmp(cmd, "provision")) {
    if (prov::ready) {
      // the box already belongs to someone: changing Wi-Fi needs the current app token
      String tok = in["token"] | "";
      if (!tokenEquals(tok)) return otgErr("token ไม่ถูกต้อง (ต้องใช้ token ปัจจุบันเพื่อแก้การตั้งค่า)");
    }
    JsonObject wf = in["wifi"];
    prov::Secrets s;
    if (prov::ready) s = prov::cur;  // keep everything the request does not override
    uint8_t modeEnum = prov::ready ? (uint8_t)prov::cur.wifiMode : (uint8_t)prov::MODE_AUTO;
    if (wf["mode"].is<const char*>() && !prov::modeFromName(wf["mode"] | "", modeEnum))
      return otgErr("โหมด Wi-Fi ไม่ถูกต้อง (auto / ap / sta)");
    s.wifiMode = modeEnum;
    const char* apS = wf["ap_ssid"] | "";
    const char* apP = wf["ap_pass"] | "";
    if (strlen(apS)) s.apSsid = apS;
    if (strlen(apP)) s.apPass = apP;
    if (s.apSsid.length() == 0) s.apSsid = "MB-" + prov::randomHex(8);
    if (s.apPass.length() == 0) s.apPass = prov::randomPass(16);
    s.apHidden = wf["hidden"] | cfg::AP_HIDDEN_DEFAULT;
    const char* stS = wf["sta_ssid"] | "";
    const char* stP = wf["sta_pass"] | "";
    if (strlen(stS)) s.staSsid = stS;
    if (strlen(stP)) s.staPass = stP;
    if (s.wifiMode == prov::MODE_AP) { s.staSsid = ""; s.staPass = ""; }  // AP-only: drop the STA config
    if (s.wifiMode == prov::MODE_STA && s.staSsid.length() == 0)
      return otgErr("ต้องระบุชื่อ Wi-Fi ที่จะให้กล่องเชื่อม (sta_ssid)");
    if (!prov::ready) s.token = prov::randomHex(32);
    if (!prov::saveSecrets(s)) return otgErr("ค่า Wi-Fi ไม่ถูกต้อง หรือบันทึกไม่สำเร็จ");
    StaticJsonDocument<768> d;
    otgFillStatus(d);
    d["ap"]["pass"] = prov::cur.apPass;  // the app must store it: the AP password may be auto-generated
    d["token"] = prov::cur.token;
    d["reboot"] = true;
    otgSendDoc(d);
    delay(100);
    ESP.restart();
    return;
  }

  if (!strcmp(cmd, "factory_reset")) {
    if (prov::ready) {
      String tok = in["token"] | "";
      if (!tokenEquals(tok)) return otgErr("token ไม่ถูกต้อง (การรีเซ็ตกล่องที่ตั้งค่าแล้วต้องใช้ token ปัจจุบัน)");
    }
    prov::wipe();
    StaticJsonDocument<128> d;
    d["ok"] = true;
    d["reboot"] = true;
    otgSendDoc(d);
    delay(100);
    ESP.restart();
    return;
  }

  if (!strcmp(cmd, "exit")) {  // leave the service window and boot normally
    StaticJsonDocument<128> d;
    d["ok"] = true;
    d["reboot"] = true;
    otgSendDoc(d);
    delay(100);
    ESP.restart();
    return;
  }

  otgErr("ไม่รู้จักคำสั่ง");
}

// Service loop. A factory device waits forever (it cannot do anything else yet); a provisioned
// device returns after cfg::OTG_WINDOW_MS so normal boot can continue.
static void otgService() {
  otgBuf = "";
  String line;
  const bool waitForever = !prov::ready;
  const uint32_t t0 = millis();
  uint32_t lastEvt = 0;
  for (;;) {
    if (otgPollLine(line)) {  // provision / factory_reset / exit restart the device inside
      otgHandleLine(line);
      continue;
    }
    const uint32_t now = millis();
    if (now - lastEvt >= 1000) { otgEvt("otg-ready"); lastEvt = now; }  // app may open the port late (most boards auto-reset on open)
    if (!waitForever && now - t0 >= cfg::OTG_WINDOW_MS) return;  // nobody came: boot normally
    yield();
  }
}

// ------------------------------------------------------------------ Wi-Fi bring-up
// Wi-Fi role chosen at OTG provisioning time:
//   auto (default) = own AP + join the user's Wi-Fi (AP+STA): the app can always reach the box
//                    over its own AP, while the box is ALSO reachable on the home network.
//   ap             = own AP only (ตัวส่ง)
//   sta            = join the user's Wi-Fi only (ตัวรับ)
static void setupWifi() {
  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  const bool wantSta = prov::ready && prov::cur.wifiMode != prov::MODE_AP && prov::cur.staSsid.length() > 0;
  const bool wantAp = prov::ready && prov::cur.wifiMode != prov::MODE_STA;
  if (wantSta && wantAp) WiFi.mode(WIFI_AP_STA);
  else if (wantSta) WiFi.mode(WIFI_STA);
  else WiFi.mode(WIFI_AP);
  if (wantAp) {
    WiFi.softAPConfig(IPAddress(192, 168, 4, 1), IPAddress(192, 168, 4, 1), IPAddress(255, 255, 255, 0));
    WiFi.softAP(prov::cur.apSsid.c_str(), prov::cur.apPass.c_str(), cfg::WIFI_CHANNEL, prov::cur.apHidden, cfg::WIFI_MAX_CLIENTS);
  }
  if (wantSta) WiFi.begin(prov::cur.staSsid.c_str(), prov::cur.staPass.c_str());
}

void setup() {
  Serial1.begin(115200);  // debug on GPIO2 (UART0 is used by K-Line)
  Serial1.printf("\nMotorBoy ECU %s\n", cfg::versionString());
  prov::loadSecrets();
  // First-time setup and service/reset happen over the USB port (OTG from the app).
  // UART0 is still on the USB pins here; kline.begin() below re-begins it at 10400 bps
  // and swaps it to the K-Line pins, which ends USB communication until the next reboot.
  Serial.begin(cfg::OTG_BAUD);
  otgService();  // returns only when the window expired on a provisioned device
  Serial.end();
  if (!LittleFS.begin()) {
    LittleFS.format();
    LittleFS.begin();
  }
  liveData.load();
  setupWifi();
  kline.begin();
  FlashJob::hook = serveIdle;
  FlashJob::batteryHook = jobBatteryOk;

  server.collectHeaders("X-MotorBoy-App");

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
  job.step();
  if (!job.busy()) livePoll();
  // Auto-detect: once the box has joined the user's Wi-Fi, advertise it there too
  // (the app finds "motorboy-<id>.local"; the box's own AP needs no discovery).
  if (!mdnsUp && prov::ready && prov::cur.wifiMode != prov::MODE_AP &&
      prov::cur.staSsid.length() > 0 && WiFi.status() == WL_CONNECTED) {
    String host = prov::cur.apSsid;
    host = host.startsWith("MB-") ? "motorboy-" + host.substring(3) : "motorboy";
    mdnsUp = MDNS.begin(host.c_str());
    if (mdnsUp) MDNS.addService("http", "tcp", 80);
  }
  if (mdnsUp) MDNS.update();
  if (rebootAt && (int32_t)(millis() - rebootAt) >= 0) {
    delay(50);
    ESP.restart();
  }
}
