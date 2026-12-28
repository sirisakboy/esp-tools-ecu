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
#ifdef HAS_RESUME
#include "box_mode.h"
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

// ---------------- simulated ECU ----------------
static std::vector<uint8_t> mem;
static uint32_t flashKB = 32;
static bool silentInfo = false;
static bool oversizeReply = false;
static int eraseCount = 0;
static int corruptAt = -1;
static int writeBlocks = 0;
static int dropBatAfterWrites = -1;
static int failWriteAt = -1;  // write block at this address is refused (NAK) while set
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
    if (failWriteAt >= 0 && (int)addr == failWriteAt) { reply({0x7D, 0x7F}); return; }  // NAK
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
  eraseCount = 0; corruptAt = -1; writeBlocks = 0; dropBatAfterWrites = -1; failWriteAt = -1;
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
#ifdef HAS_RESUME  // G-I need the resume/abort API; the original headers do not have it
  } else if (!strcmp(sc, "G")) {
    printf("G: write refused mid-way, then continue from the failed block\n");
    reset(SZ);
    LittleFS.files[cfg::F_UPLOAD] = std::make_shared<Blob>(); LittleFS.files[cfg::F_UPLOAD]->d = img;
    LittleFS.files[cfg::F_BACKUP] = std::make_shared<Blob>(); LittleFS.files[cfg::F_BACKUP]->d.assign(SZ, 0x11);
    failWriteAt = 0x4000;
    CHECK(job.startFlash(false, err), "startFlash accepted");
    runJob(job);
    CHECK(job.state == JobState::Failed, "write fails at 0x4000");
    CHECK(job.resumable(), "failed write is resumable");
    CHECK(job.resumeAt() == 0x4000, "resume point = first unwritten block");
    CHECK(eraseCount == 1, "erase happened once before the failure");
    failWriteAt = -1;  // the fault clears (e.g. reconnect)
    CHECK(job.startResume(err), "resume accepted");
    runJob(job);
    CHECK(job.state == JobState::Done, "resume completes and passes verify");
    CHECK(eraseCount == 1, "resume does NOT erase again");
    CHECK(mem == img, "ECU memory equals image after resume");
    CHECK(!job.resumable(), "resume state cleared after success");
    printf("  msg: %s\n", job.msg);
  } else if (!strcmp(sc, "H")) {
    printf("H: nothing to resume, and an image that changed is refused\n");
    reset(SZ);
    LittleFS.files[cfg::F_UPLOAD] = std::make_shared<Blob>(); LittleFS.files[cfg::F_UPLOAD]->d = img;
    LittleFS.files[cfg::F_BACKUP] = std::make_shared<Blob>(); LittleFS.files[cfg::F_BACKUP]->d.assign(SZ, 0x11);
    CHECK(!job.startResume(err), "no resume without a failed write");
    failWriteAt = 0x4000;
    CHECK(job.startFlash(false, err), "startFlash accepted");
    runJob(job);
    CHECK(job.resumable(), "failed write is resumable");
    LittleFS.files[cfg::F_UPLOAD]->d = makeImage(SZ, 99);  // a different image is uploaded
    failWriteAt = -1;
    CHECK(!job.startResume(err), "resume refused when the image changed");
  } else if (!strcmp(sc, "I")) {
    printf("I: abort refused while the ECU may be in flash mode\n");
    reset(SZ);
    LittleFS.files[cfg::F_UPLOAD] = std::make_shared<Blob>(); LittleFS.files[cfg::F_UPLOAD]->d = img;
    LittleFS.files[cfg::F_BACKUP] = std::make_shared<Blob>(); LittleFS.files[cfg::F_BACKUP]->d.assign(SZ, 0x11);
    CHECK(job.startFlash(false, err), "startFlash accepted");
    int guard = 0;
    while (!job.criticalPhase() && guard++ < 100000) job.step();
    CHECK(job.criticalPhase(), "reached a critical phase");
    CHECK(!job.abort(), "abort refused in critical phase");
    runJob(job);
    CHECK(job.state == JobState::Done, "job not cut short by a refused abort");
    } else if (!strcmp(sc, "J")) {
    // Box mode table: the mode follows the real job state, and each row of the table is checked.
    printf("J: box modes and the command table (include/box_mode.h)\n");
    namespace B = box;
    auto setup = [&]() {
      reset(SZ);
      LittleFS.files[cfg::F_UPLOAD] = std::make_shared<Blob>(); LittleFS.files[cfg::F_UPLOAD]->d = img;
      LittleFS.files[cfg::F_BACKUP] = std::make_shared<Blob>(); LittleFS.files[cfg::F_BACKUP]->d.assign(SZ, 0x11);
    };
    auto toCritical = [&]() { int g = 0; while (!job.criticalPhase() && g++ < 100000) job.step(); };
    // Idle
    setup();
    CHECK(B::modeOf(job, false) == B::Mode::Idle, "no job -> Idle");
    CHECK(B::allowed(B::Mode::Idle, B::Cmd::FlashStart), "Idle: flash start allowed (handler gates still apply)");
    CHECK(!B::allowed(B::Mode::Idle, B::Cmd::Abort), "Idle: abort refused (no job)");
    CHECK(!B::allowed(B::Mode::Idle, B::Cmd::FlashResume), "Idle: resume refused (no failed write)");
    // Reading: a dump only reads the ECU
    CHECK(job.startDump(err), "dump accepted");
    CHECK(B::modeOf(job, false) == B::Mode::Reading, "dump running -> Reading");
    CHECK(B::allowed(B::Mode::Reading, B::Cmd::Abort), "Reading: abort allowed (dump can stop safely)");
    CHECK(!B::allowed(B::Mode::Reading, B::Cmd::FlashStart), "Reading: flash start refused");
    CHECK(!B::allowed(B::Mode::Reading, B::Cmd::Download), "Reading: download refused (file still growing)");
    CHECK(!B::allowed(B::Mode::Reading, B::Cmd::Live), "Reading: live on refused");
    runJob(job);
    CHECK(B::modeOf(job, false) == B::Mode::Idle, "dump finished -> Idle");
    // FlashSession: the ECU is in flash mode
    setup();
    CHECK(job.startFlash(false, err), "flash accepted");
    toCritical();
    CHECK(B::modeOf(job, false) == B::Mode::FlashSession, "Enter..Finish -> FlashSession");
    CHECK(!B::allowed(B::Mode::FlashSession, B::Cmd::Abort), "FlashSession: abort refused");
    CHECK(!B::allowed(B::Mode::FlashSession, B::Cmd::Dismiss), "FlashSession: dismiss refused");
    CHECK(!B::allowed(B::Mode::FlashSession, B::Cmd::Upload), "FlashSession: upload refused");
    CHECK(!B::allowed(B::Mode::FlashSession, B::Cmd::Connect), "FlashSession: connect refused");
    CHECK(B::allowed(B::Mode::FlashSession, B::Cmd::Status), "FlashSession: status allowed");
    runJob(job);
    // WriteFailed: failed after erase at a known block
    setup();
    failWriteAt = 0x4000;
    CHECK(job.startFlash(false, err), "flash accepted (write fault)");
    runJob(job);
    CHECK(B::modeOf(job, false) == B::Mode::WriteFailed, "write failed mid-way -> WriteFailed");
    CHECK(B::allowed(B::Mode::WriteFailed, B::Cmd::FlashResume), "WriteFailed: resume allowed");
    CHECK(!B::allowed(B::Mode::WriteFailed, B::Cmd::FlashStart), "WriteFailed: start over (erase again) refused");
    CHECK(!B::allowed(B::Mode::WriteFailed, B::Cmd::Dismiss), "WriteFailed: dismiss refused (would drop the resume)");
    CHECK(!B::allowed(B::Mode::WriteFailed, B::Cmd::Upload), "WriteFailed: replacing the image refused");
    CHECK(!B::allowed(B::Mode::WriteFailed, B::Cmd::Ota), "WriteFailed: OTA reboot refused");
    CHECK(!B::allowed(B::Mode::WriteFailed, B::Cmd::DtcClear), "WriteFailed: DTC clear refused");
    CHECK(B::allowed(B::Mode::WriteFailed, B::Cmd::Download), "WriteFailed: download allowed");
    failWriteAt = -1;
    // Stuck: failed after erase, not resumable (verify mismatch)
    setup();
    corruptAt = 0x1234;
    CHECK(job.startFlash(false, err), "flash accepted (verify fault)");
    runJob(job);
    CHECK(B::modeOf(job, false) == B::Mode::Stuck, "verify failed after erase -> Stuck");
    CHECK(!B::allowed(B::Mode::Stuck, B::Cmd::FlashStart), "Stuck: flash start refused");
    CHECK(!B::allowed(B::Mode::Stuck, B::Cmd::FlashResume), "Stuck: resume refused (not resumable)");
    CHECK(!B::allowed(B::Mode::Stuck, B::Cmd::Dismiss), "Stuck: dismiss refused (would hide the danger)");
    CHECK(B::allowed(B::Mode::Stuck, B::Cmd::Connect), "Stuck: connect (probe) allowed");
    CHECK(B::allowed(B::Mode::Stuck, B::Cmd::Download), "Stuck: download allowed");
    corruptAt = -1;
    // Failed before erase: the ECU was not changed, so the box is Idle again.
    // (Test setup only: clear the finished Stuck job at engine level. The table is not bypassed.)
    CHECK(job.dismiss(err), "test setup: clear the finished job");
    setup();
    dropBatAfterWrites = -1;
    LittleFS.files[cfg::F_UPLOAD]->d.clear();  // no image -> refused before any ECU access
    CHECK(!job.startFlash(false, err), "flash refused without an image");
    CHECK(B::modeOf(job, false) == B::Mode::Idle, "refused before start -> Idle");
    // Ota: the box is busy with a firmware upload
    CHECK(B::modeOf(job, true) == B::Mode::Ota, "OTA upload -> Ota");
    CHECK(!B::allowed(B::Mode::Ota, B::Cmd::Upload), "Ota: upload refused");
    CHECK(!B::allowed(B::Mode::Ota, B::Cmd::FlashStart), "Ota: flash start refused");
    // Every mode: status is always allowed; only Reading may abort; only WriteFailed may resume
    bool statusAll = true, abortOnlyReading = true, resumeOnlyFailed = true;
    for (int m = 0; m <= (int)B::Mode::Ota; m++) {
      statusAll = statusAll && B::allowed((B::Mode)m, B::Cmd::Status);
      abortOnlyReading = abortOnlyReading && (B::allowed((B::Mode)m, B::Cmd::Abort) == ((B::Mode)m == B::Mode::Reading));
      resumeOnlyFailed = resumeOnlyFailed && (B::allowed((B::Mode)m, B::Cmd::FlashResume) == ((B::Mode)m == B::Mode::WriteFailed));
    }
    CHECK(statusAll, "status is allowed in every mode");
    CHECK(abortOnlyReading, "abort is allowed only while reading");
    CHECK(resumeOnlyFailed, "resume is allowed only after a failed write");
    CHECK(!B::allowed(B::Mode::FlashSession, B::Cmd::Download), "FlashSession: download refused");
#endif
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
  printf("RESULT %s failures=%d\n", sc, failures);
  return failures ? 1 : 0;
}
