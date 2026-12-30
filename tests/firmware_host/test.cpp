// Host-side test harness: simulated K-line ECU + LittleFS mock.
// Run: tests/firmware_host/run.sh
// Usage: test <scenario>   (A happy, B silent-info, C corrupt-write, D battery-before-erase,
//                           E battery-drop-mid-write, F oversized-answer)
#include "Arduino.h"
#include "LittleFS.h"
#include "config.h"
#include "kline.h"
#include "checksum.h"
#include "ecu_flash.h"
#ifdef HAS_PROV_V2
#include "EEPROM.h"
#include "provision.h"
#endif
#include <cstdio>
#include <cstdlib>

uint32_t gMillis = 0;
uint32_t millis() { return ++gMillis; }
void delay(uint32_t) {}
void delayMicroseconds(uint32_t) {}
void yield() {}
SerialClass Serial;
LittleFSClass LittleFS;
#ifdef HAS_PROV_V2
EEPROMClass EEPROM;
#endif

// ---------------- simulated ECU ----------------
static std::vector<uint8_t> mem;
static uint32_t flashKB = 32;
static bool silentInfo = false;
static bool oversizeReply = false;
static int eraseCount = 0;
static int corruptAt = -1;
static int writeBlocks = 0;
static int dropBatAfterWrites = -1;
static float batV = 13.8f;
static std::vector<uint8_t> cur;

static void reply(const std::vector<uint8_t>& payload) {
  std::vector<uint8_t> f;
  f.push_back(0x02);
  f.push_back((uint8_t)(payload.size() + 3));
  for (uint8_t b : payload) f.push_back(b);
  uint8_t s = 0;
  for (uint8_t b : f) s += b;
  f.push_back((uint8_t)(0x100 - s));
  for (uint8_t b : f) Serial.rx.push_back(b);
}

static void handleFrame() {
  if (cur[0] != 0x72) return;  // only tester->ECU frames here
  uint8_t cmd = cur[2];
  const uint8_t* d = cur.data() + 3;
  size_t n = cur.size() - 4;
  if (cmd == 0x7B) {
    uint8_t sub = d[0];
    if (sub == 0x03) {
      if (silentInfo) return;
      if (oversizeReply) {
        std::vector<uint8_t> p = {0x7B, 0x03};
        for (int i = 0; i < 200; i++) p.push_back((uint8_t)i);
        reply(p);
        return;
      }
      reply({0x7B, 0x03, (uint8_t)(flashKB >> 8), (uint8_t)flashKB});
    } else if (sub == 0x00) reply({0x7B, 0x00});
    else if (sub == 0x01) { eraseCount++; std::fill(mem.begin(), mem.end(), 0xFF); reply({0x7B, 0x01}); }
    else if (sub == 0x02) reply({0x7B, 0x02});
  } else if (cmd == 0x7C) {
    uint32_t a = (d[1] << 16) | (d[2] << 8) | d[3]; (void)a;
    uint32_t addr = ((uint32_t)d[0] << 16) | (d[1] << 8) | d[2];
    uint8_t len = d[3];
    std::vector<uint8_t> p = {0x7C};
    for (uint8_t i = 0; i < len; i++) p.push_back(mem[addr + i]);
    reply(p);
  } else if (cmd == 0x7D) {
    uint32_t addr = ((uint32_t)d[0] << 16) | (d[1] << 8) | d[2];
    uint8_t len = d[3];
    for (uint8_t i = 0; i < len; i++) {
      uint32_t at = addr + i;
      mem[at] = d[4 + i];
      if (corruptAt >= 0 && (int)at == corruptAt) mem[at] ^= 0x01;  // simulated bit error
    }
    writeBlocks++;
    if (dropBatAfterWrites >= 0 && writeBlocks >= dropBatAfterWrites) batV = 11.2f;
    reply({0x7D, 0x00});
  } else if (cmd == 0x71) {
    std::vector<uint8_t> p = {0x71, d[0], 0, 0, 0, 0, 0, 0, 0, 0, 0, (uint8_t)(batV * 10.0f + 0.5f)};
    reply(p);
  }
  (void)n;
}

void simTxByte(uint8_t b) {
  cur.push_back(b);
  if (cur.size() >= 2 && cur.size() == cur[1]) {
    handleFrame();
    cur.clear();
  }
}

// battery gate used by the job, same rule as main.cpp jobBatteryOk()
void (*FlashJob::hook)() = nullptr;
#ifdef HAS_H2
bool (*FlashJob::batteryHook)() = nullptr;
#endif
static KLine kline;
static bool testBatteryOk() {
  uint8_t buf[96];
  size_t n = 0;
  if (!kline.readTable(cfg::TABLE_ENGINE, buf, n)) return false;
  if (n < 10) return false;
  return buf[9] * 0.1f > cfg::BAT_CRIT_V;
}

static std::vector<uint8_t> makeImage(size_t size, uint32_t seed) {
  std::vector<uint8_t> img(size);
  uint32_t x = seed;
  for (size_t i = 0; i < size - 2; i++) { x = x * 1103515245u + 12345u; img[i] = (uint8_t)(x >> 16); }
  uint32_t sum = 0;
  for (size_t i = 0; i + 1 < size - 2 + 2; i += 2) {
    if (i >= size - 2) break;
    sum += (img[i] << 8) | img[i + 1];
  }
  uint16_t comp = (uint16_t)(0x10000 - (sum & 0xFFFF));
  img[size - 2] = comp >> 8;
  img[size - 1] = comp & 0xFF;
  return img;
}

static void reset(size_t size) {
  mem.assign(size, 0x5A);
  eraseCount = 0; corruptAt = -1; writeBlocks = 0; dropBatAfterWrites = -1;
  silentInfo = false; oversizeReply = false; batV = 13.8f;
  cur.clear(); Serial.rx.clear();
  LittleFS.files.clear();
}

static int failures = 0;
#define CHECK(cond, msg) do { if (cond) printf("  PASS %s\n", msg); else { printf("  FAIL %s\n", msg); failures++; } } while (0)

static void runJob(FlashJob& job) {
  for (int i = 0; i < 2000000 && job.busy(); i++) job.step();
}

int main(int argc, char** argv) {
  const char* sc = argc > 1 ? argv[1] : "A";
  kline.begin();
  FlashJob job(kline);
  FlashJob::hook = nullptr;
#ifdef HAS_H2
  FlashJob::batteryHook = testBatteryOk;
#endif
  const size_t SZ = 32 * 1024;
  std::vector<uint8_t> img = makeImage(SZ, 7);
  String err;

  if (!strcmp(sc, "A")) {
    printf("A: normal flash, no backup yet\n");
    reset(SZ);
    LittleFS.files[cfg::F_UPLOAD] = std::make_shared<Blob>(); LittleFS.files[cfg::F_UPLOAD]->d = img;
    std::vector<uint8_t> old(mem);
    CHECK(job.startFlash(false, err), "startFlash accepted valid image");
    runJob(job);
    CHECK(job.state == JobState::Done, "job reports Done");
    CHECK(mem == img, "ECU memory equals image");
    CHECK(LittleFS.files.count(cfg::F_BACKUP) && LittleFS.files[cfg::F_BACKUP]->d == old, "original backup saved before erase");
    printf("  msg: %s\n", job.msg);
  } else if (!strcmp(sc, "B")) {
    printf("B (H1): ECU silent on size query, backup already present\n");
    reset(SZ);
    silentInfo = true;
    LittleFS.files[cfg::F_UPLOAD] = std::make_shared<Blob>(); LittleFS.files[cfg::F_UPLOAD]->d = img;
    LittleFS.files[cfg::F_BACKUP] = std::make_shared<Blob>(); LittleFS.files[cfg::F_BACKUP]->d.assign(SZ, 0x11);
    std::vector<uint8_t> old(mem);
    CHECK(job.startFlash(false, err), "startFlash accepted");
    runJob(job);
    CHECK(job.state == JobState::Failed, "job must FAIL when ECU size unknown");
    CHECK(eraseCount == 0, "ECU must NOT be erased");
    CHECK(mem == old, "ECU memory untouched");
    printf("  msg: %s\n", job.msg);
  } else if (!strcmp(sc, "C")) {
    printf("C (H3): one bit flipped during write\n");
    reset(SZ);
    corruptAt = 0x1234;
    LittleFS.files[cfg::F_UPLOAD] = std::make_shared<Blob>(); LittleFS.files[cfg::F_UPLOAD]->d = img;
    LittleFS.files[cfg::F_BACKUP] = std::make_shared<Blob>(); LittleFS.files[cfg::F_BACKUP]->d.assign(SZ, 0x11);
    CHECK(job.startFlash(false, err), "startFlash accepted");
    runJob(job);
    CHECK(job.state == JobState::Failed, "job must FAIL when read-back mismatches");
    printf("  msg: %s\n", job.msg);
  } else if (!strcmp(sc, "D")) {
    printf("D (H2): battery already at 11.2 V before erase\n");
    reset(SZ);
    batV = 11.2f;
    LittleFS.files[cfg::F_UPLOAD] = std::make_shared<Blob>(); LittleFS.files[cfg::F_UPLOAD]->d = img;
    LittleFS.files[cfg::F_BACKUP] = std::make_shared<Blob>(); LittleFS.files[cfg::F_BACKUP]->d.assign(SZ, 0x11);
    CHECK(job.startFlash(false, err), "startFlash accepted");
    runJob(job);
    CHECK(job.state == JobState::Failed, "job must FAIL on low battery");
    CHECK(eraseCount == 0, "no erase when battery is low");
    printf("  msg: %s\n", job.msg);
  } else if (!strcmp(sc, "E")) {
    printf("E (H2): battery drops during write\n");
    reset(SZ);
    dropBatAfterWrites = 16;
    LittleFS.files[cfg::F_UPLOAD] = std::make_shared<Blob>(); LittleFS.files[cfg::F_UPLOAD]->d = img;
    LittleFS.files[cfg::F_BACKUP] = std::make_shared<Blob>(); LittleFS.files[cfg::F_BACKUP]->d.assign(SZ, 0x11);
    CHECK(job.startFlash(false, err), "startFlash accepted");
    runJob(job);
    CHECK(job.state == JobState::Failed, "job must STOP when battery drops mid-write");
    printf("  msg: %s\n", job.msg);
  } else if (!strcmp(sc, "F")) {
    printf("F (H4): ECU answers with a 200-byte frame to a 1-byte request\n");
    reset(SZ);
    oversizeReply = true;
    uint8_t out[16];
    size_t n = 0;
    const uint8_t d[1] = {0x03};
    bool ok = kline.request(cfg::CMD_FLASH_SESSION, d, 1, out, n);
    CHECK(!ok, "oversized answer rejected");
    printf("  (no sanitizer report = no overflow)\n");
  }
#ifdef HAS_PROV_V2
  else if (!strcmp(sc, "G")) {
    printf("G (provision v2): OTG provisioning round-trip + corrupted record + wipe\n");
    EEPROM.mem.assign(sizeof(prov::Record), 0xFF);
    prov::loadSecrets();
    CHECK(!prov::ready, "fresh device is unprovisioned");
    prov::Secrets s;
    s.apSsid = "MB-1a2b3c4d";
    s.apPass = "wifipassword";
    s.staSsid = "home-wifi";
    s.staPass = "homepassword";
    s.token = "0123456789abcdef0123456789abcdef";
    s.wifiMode = prov::MODE_AUTO;
    s.apHidden = true;
    CHECK(prov::saveSecrets(s), "saveSecrets accepts a valid AUTO config");
    CHECK(prov::ready, "device becomes provisioned");
    CHECK(prov::cur.token == "0123456789abcdef0123456789abcdef", "token survives save/load");
    CHECK(prov::cur.apSsid == "MB-1a2b3c4d", "AP ssid survives save/load");
    CHECK(prov::cur.staSsid == "home-wifi", "STA ssid survives save/load");
    CHECK(prov::cur.wifiMode == prov::MODE_AUTO, "wifi mode survives save/load");
    CHECK(prov::cur.apHidden, "AP hidden flag survives save/load");
    EEPROM.mem[10] ^= 0x01;  // flip a bit inside the record: CRC must fail
    prov::loadSecrets();
    CHECK(!prov::ready, "corrupted EEPROM record -> factory state (re-provisionable over OTG)");
    prov::wipe();
    prov::loadSecrets();
    CHECK(!prov::ready, "wipe() leaves the device unprovisioned");
    printf("  msg: mode=%s\n", prov::modeName(prov::MODE_STA));
  } else if (!strcmp(sc, "H")) {
    printf("H (provision v2): invalid configs are rejected, nothing is saved\n");
    EEPROM.mem.assign(sizeof(prov::Record), 0xFF);
    prov::loadSecrets();
    CHECK(!prov::ready, "start unprovisioned");
    prov::Secrets s;
    s.apSsid = "MB-test";
    s.apPass = "short";
    s.token = "0123456789abcdef0123456789abcdef";
    s.wifiMode = prov::MODE_AP;
    CHECK(!prov::saveSecrets(s), "short AP password rejected");
    s.apPass = "goodpassword";
    s.token = "tooshort";
    CHECK(!prov::saveSecrets(s), "short token rejected");
    s.token = "0123456789abcdef0123456789abcdef";
    s.wifiMode = prov::MODE_STA;
    s.staSsid = "";
    s.staPass = "";
    CHECK(!prov::saveSecrets(s), "STA mode without sta_ssid rejected");
    s.staSsid = "home-wifi";
    s.staPass = "";
    CHECK(!prov::saveSecrets(s), "STA network without a password rejected");
    s.staPass = "homepassword";
    CHECK(prov::saveSecrets(s), "valid STA config accepted");
    CHECK(prov::ready, "device provisioned");
    CHECK(prov::cur.wifiMode == prov::MODE_STA, "STA mode stored");
    uint8_t m = 99;
    CHECK(!prov::modeFromName("bogus", m), "unknown mode name rejected");
    CHECK(prov::modeFromName("auto", m) && m == prov::MODE_AUTO, "mode names map back to the enum");
    CHECK(strcmp(prov::modeName(prov::MODE_AP), "ap") == 0, "modeName(AP) == ap");
  }
#endif
  printf("RESULT %s failures=%d\n", sc, failures);
  return failures ? 1 : 0;
}
