// Cooperative Flash job engine: dump / write / recovery.
// step() performs ONE block per call so the web server stays responsive.
#pragma once
#include <Arduino.h>
#include <LittleFS.h>
#include "config.h"
#include "kline.h"
#include "checksum.h"

enum class JobKind : uint8_t { None, Dump, Flash, Recovery };
enum class JobState : uint8_t { Idle, Running, Done, Failed, Aborted };
enum class Phase : uint8_t { Info, Backup, Enter, Erase, Write, Verify, Finish, End };

class FlashJob {
 public:
  JobKind kind = JobKind::None;
  JobState state = JobState::Idle;
  Phase phase = Phase::End;
  uint32_t total = 0;
  uint32_t done = 0;
  char msg[160] = "";
  char stage[10] = "";

  explicit FlashJob(KLine& k) : k_(k) {}

  bool busy() const { return state == JobState::Running; }
  // Box-mode inputs (see include/box_mode.h and docs/BOX_MODES.md).
  // readingPhase: only reads the ECU (dump, or flash Info/Backup). The ECU is not in flash mode yet.
  bool readingPhase() const { return busy() && (kind == JobKind::Dump || phase == Phase::Info || phase == Phase::Backup); }
  // erased: the ECU flash was (or may have been) erased in this write attempt. Set just before the erase request.
  bool erased() const { return erased_; }
  uint8_t pct() const { return total ? (uint8_t)(((uint64_t)done * 100ULL) / total) : 0; }
  // Refused (returns false) once the ECU may be in flash mode; the guard lives here, not only in the HTTP handler.
  bool abort() { if (!busy() || criticalPhase()) return false; abortReq_ = true; return true; }
  // From entering the flash session to the end of verify, an abort would leave the ECU in flash mode
  // or with a half-written image. The request is refused in these phases (the job runs to its end or fails).
  bool criticalPhase() const {
    return phase == Phase::Enter || phase == Phase::Erase || phase == Phase::Write ||
           phase == Phase::Verify || phase == Phase::Finish;
  }

  const char* kindName() const {
    switch (kind) {
      case JobKind::Dump: return "dump";
      case JobKind::Flash: return "flash";
      case JobKind::Recovery: return "recovery";
      default: return "none";
    }
  }
  const char* stateName() const {
    switch (state) {
      case JobState::Running: return "running";
      case JobState::Done: return "done";
      case JobState::Failed: return "failed";
      case JobState::Aborted: return "aborted";
      default: return "idle";
    }
  }

  bool startDump(String& err) {
    if (busy()) { err = "งานอื่นกำลังทำงาน"; return false; }
    resumable_ = false;
    reset(JobKind::Dump, false);
    outPath_ = cfg::F_DUMP;
    setStage("info");
    setMsg("ตรวจขนาดแฟลช ECU");
    phase = Phase::Info;
    state = JobState::Running;
    return true;
  }

  // A write that failed mid-way (after the erase) can continue from the failed block.
  bool resumable() const { return resumable_; }
  uint32_t resumeAt() const { return resumeAt_; }

  // CRC32 + size of a LittleFS file (used to tie a resume to the exact image that failed).
  static bool fileCrc(const char* path, uint32_t& crcOut, uint32_t& sizeOut) {
    File f = LittleFS.open(path, "r");
    if (!f) return false;
    uint32_t c = 0xFFFFFFFFUL, n = 0;
    uint8_t buf[128];
    while (f.available()) {
      size_t k = f.read(buf, sizeof(buf));
      for (size_t i = 0; i < k; i++) {
        c ^= buf[i];
        for (int b = 0; b < 8; b++) c = (c >> 1) ^ (0xEDB88320UL & (0UL - (c & 1UL)));
      }
      n += k;
      yield();
    }
    f.close();
    crcOut = ~c;
    sizeOut = n;
    return true;
  }

  // Continue the failed write: re-enter the flash session, skip the erase, write from resumeAt_,
  // then the normal full read-back verify. Verify is what proves the ECU image is correct.
  bool startResume(String& err) {
    if (busy()) { err = "งานอื่นกำลังทำงาน"; return false; }
    if (!resumable_) { err = "ไม่มีงานเขียนที่ล้มกลางทางให้ทำต่อ"; return false; }
    ck::Report r;
    uint32_t crc = 0, sz0 = 0;
    if (!fileCrc(cfg::F_UPLOAD, crc, sz0) || sz0 != resumeSize_ || crc != resumeCrc_) {
      err = "ไฟล์ภาพไม่ใช่ไฟล์เดิมของงานที่ล้ม ใช้ WRITE ใหม่";
      return false;
    }
    if (!ck::analyze(cfg::F_UPLOAD, r) || !r.exists || !r.sizeOk || !r.valid) { err = "Checksum ไม่ผ่าน ทำต่อไม่ได้"; return false; }
    uint32_t sz = resumeSize_, at = resumeAt_;
    reset(JobKind::Flash, false);
    imgPath_ = cfg::F_UPLOAD;
    imgSize_ = sz;
    total = sz;
    done = at;
    resuming_ = true;
    erased_ = true;  // the earlier attempt already erased the flash
    setStage("enter");
    setMsg("ทำต่อจากจุดที่ล้ม: เข้าโหมดแฟลชใหม่");
    phase = Phase::Enter;
    state = JobState::Running;
    return true;
  }

  // Clears a finished job from the status (Done/Failed/Aborted -> Idle). Never touches the ECU.
  bool dismiss(String& err) {
    if (busy()) { err = "งานกำลังทำงาน"; return false; }
    if (state == JobState::Done || state == JobState::Failed || state == JobState::Aborted) {
      state = JobState::Idle;
      setMsg("");
      setStage("");
    }
    return true;
  }

  bool startFlash(bool recovery, String& err) {
    if (busy()) { err = "งานอื่นกำลังทำงาน"; return false; }
    const char* path = recovery ? cfg::F_BACKUP : cfg::F_UPLOAD;
    ck::Report r;
    if (!ck::analyze(path, r) || !r.exists) { err = recovery ? "ไม่พบ /backup_orig.bin" : "ยังไม่ได้เลือกไฟล์"; return false; }
    if (!r.sizeOk) { err = "ขนาดไฟล์ไม่รองรับ (32–384KB)"; return false; }
    if (!r.valid) { err = "Checksum ไม่ผ่าน กรุณาตรวจเช็ก/ซ่อมก่อน"; return false; }
    // Only a start that passed every check may drop the resume state (a refused start must not lose it).
    resumable_ = false;
    reset(recovery ? JobKind::Recovery : JobKind::Flash, recovery);
    imgPath_ = path;
    imgSize_ = r.size;
    total = r.size;
    setStage("info");
    setMsg(recovery ? "Recovery: ตรวจ ECU" : "ตรวจขนาดแฟลช ECU");
    phase = Phase::Info;
    state = JobState::Running;
    return true;
  }

  void step() {
    if (!busy()) return;
    k_.idleHook = hook;
    k_.byteGapUs = recovery_ ? cfg::SAFE_GAP_US : 0;
    if (abortReq_) { finishAbort(); k_.idleHook = nullptr; k_.byteGapUs = 0; return; }
    switch (phase) {
      case Phase::Info: doInfo(); break;
      case Phase::Backup: doRead(); break;
      case Phase::Enter: doEnter(); break;
      case Phase::Erase: doErase(); break;
      case Phase::Write: doWrite(); break;
      case Phase::Verify: doVerify(); break;
      case Phase::Finish: doFinish(); break;
      default: break;
    }
    k_.idleHook = nullptr;
    k_.byteGapUs = 0;
  }

  static void (*hook)();
  // Battery gate: returns true while the car battery is above BAT_CRIT_V.
  // Installed by main.cpp; checked before erase and periodically during write (H2).
  static bool (*batteryHook)();

 private:
  KLine& k_;
  bool abortReq_ = false;
  bool recovery_ = false;
  bool resumable_ = false;  // last flash write failed after the erase; can continue from resumeAt_
  bool resuming_ = false;   // this attempt continues an earlier write (no erase)
  bool erased_ = false;     // the ECU flash was erased in this write attempt
  uint32_t resumeAt_ = 0;
  uint32_t resumeSize_ = 0;
  uint32_t resumeCrc_ = 0;  // CRC32 of the image that failed; resume must continue that exact image
  const char* outPath_ = cfg::F_DUMP;
  const char* imgPath_ = cfg::F_UPLOAD;
  uint32_t imgSize_ = 0;
  uint32_t flashSize_ = 0;
  uint16_t blk_ = cfg::NORMAL_BLOCK;
  uint8_t retries_ = cfg::NORMAL_RETRY;
  File file_;

  void reset(JobKind k, bool rec) {
    if (file_) file_.close();
    kind = k;
    recovery_ = rec;
    abortReq_ = false;
    resuming_ = false;
    erased_ = false;
    total = done = 0;
    flashSize_ = imgSize_ = 0;
    blk_ = rec ? cfg::SAFE_BLOCK : cfg::NORMAL_BLOCK;
    retries_ = rec ? cfg::SAFE_RETRY : cfg::NORMAL_RETRY;
    msg[0] = 0;
  }
  void setMsg(const char* m) { strlcpy(msg, m, sizeof(msg)); }
  void setStage(const char* s) { strlcpy(stage, s, sizeof(stage)); }
  void fail(const char* m) {
    if (file_) file_.close();
    if (phase == Phase::Write && kind == JobKind::Flash && !recovery_) {
      resumeAt_ = done;  // done only moves after an acknowledged block, so this is the first unwritten block
      resumeSize_ = imgSize_;
      uint32_t sz = 0;
      resumable_ = fileCrc(imgPath_, resumeCrc_, sz) && sz == imgSize_;
    }
    setMsg(m);
    state = JobState::Failed;
    phase = Phase::End;
  }
  void finishAbort() {
    if (file_) file_.close();
    state = JobState::Aborted;
    bool danger = (phase == Phase::Erase || phase == Phase::Write);
    setMsg(danger ? "ยกเลิกกลางการเขียน! ใช้ Recovery ทันที" : "ยกเลิกแล้ว");
    phase = Phase::End;
  }

  template <size_t N>
  bool tx(uint8_t cmd, const uint8_t* d, size_t n, uint8_t (&out)[N], size_t& len, uint32_t to = cfg::RESP_TIMEOUT_MS * 2) {
    for (uint8_t i = 0; i <= retries_; i++) {
      if (k_.request(cmd, d, n, out, len, to)) return true;
      uint32_t t0 = millis();
      while (millis() - t0 < 25) { yield(); }
    }
    return false;
  }

  void doInfo() {
    uint8_t out[32];
    size_t n = 0;
    const uint8_t d[1] = {cfg::SUB_INFO};
    if (tx(cfg::CMD_FLASH_SESSION, d, 1, out, n) && n >= 4 && out[0] == cfg::CMD_FLASH_SESSION && out[1] == cfg::SUB_INFO) {
      flashSize_ = (((uint32_t)out[2] << 8) | out[3]) * 1024UL;
    }
    if (kind == JobKind::Dump) {
      if (!ck::sizeSupported(flashSize_)) return fail("ECU ไม่ตอบขนาดแฟลช (ตรวจสายและ Kernel)");
      total = flashSize_;
      return startRead(cfg::F_DUMP, "dump", "กำลังดูดไฟล์ Flash");
    }
    // H1: never erase unless the ECU has confirmed its flash size AND it matches the image.
    // A silent ECU (flashSize_ == 0) must not fall through to erase/write.
    if (!flashSize_) return fail("ECU ไม่ตอบขนาดแฟลช ยกเลิกเพื่อความปลอดภัย (ยังไม่ได้ลบ)");
    if (flashSize_ != imgSize_) {
      char b[160];
      snprintf(b, sizeof(b), "ไฟล์ %luKB ไม่ตรงกับ ECU %luKB (ยังไม่ได้ลบ)", (unsigned long)(imgSize_ / 1024), (unsigned long)(flashSize_ / 1024));
      return fail(b);
    }
    if (!recovery_ && !LittleFS.exists(cfg::F_BACKUP)) {
      total = flashSize_;
      return startRead(cfg::F_BACKUP, "backup", "สำรองไฟล์เดิม /backup_orig.bin");
    }
    beginEnter();
  }

  void startRead(const char* path, const char* st, const char* m) {
    file_ = LittleFS.open(path, "w");
    if (!file_) return fail("เปิดไฟล์ปลายทางไม่ได้ (พื้นที่เต็ม?)");
    outPath_ = path;
    done = 0;
    setStage(st);
    setMsg(m);
    phase = Phase::Backup;
  }

  void doRead() {
    uint32_t n = total - done;
    if (n > blk_) n = blk_;
    uint8_t d[4] = {(uint8_t)(done >> 16), (uint8_t)(done >> 8), (uint8_t)done, (uint8_t)n};
    uint8_t out[250];
    size_t len = 0;
    if (!tx(cfg::CMD_READ_BLOCK, d, 4, out, len) || len != n + 1 || out[0] != cfg::CMD_READ_BLOCK) {
      char b[80];
      snprintf(b, sizeof(b), "อ่านล้มเหลวที่ 0x%06lX", (unsigned long)done);
      return fail(b);
    }
    if ((uint32_t)file_.write(out + 1, n) != n) return fail("เขียนไฟล์ไม่สำเร็จ (พื้นที่เต็ม?)");
    done += n;
    if (done < total) return;
    file_.close();
    if (kind == JobKind::Dump) {
      if (!LittleFS.exists(cfg::F_BACKUP)) copyFile(cfg::F_DUMP, cfg::F_BACKUP);
      setMsg("ดูดไฟล์สำเร็จ");
      state = JobState::Done;
      phase = Phase::End;
      return;
    }
    beginEnter();
  }

  void copyFile(const char* from, const char* to) {
    File a = LittleFS.open(from, "r");
    File b = LittleFS.open(to, "w");
    if (!a || !b) { if (a) a.close(); if (b) b.close(); return; }
    uint8_t buf[256];
    while (a.available()) {
      size_t n = a.read(buf, sizeof(buf));
      if (!n) break;
      b.write(buf, n);
      yield();
    }
    a.close();
    b.close();
  }

  void beginEnter() {
    total = imgSize_;
    done = 0;
    setStage("enter");
    setMsg("เข้าโหมดแฟลช");
    phase = Phase::Enter;
  }

  void doEnter() {
    uint8_t out[16];
    size_t n = 0;
    const uint8_t d[1] = {cfg::SUB_ENTER};
    if (!tx(cfg::CMD_FLASH_SESSION, d, 1, out, n) || n < 2 || out[1] != cfg::SUB_ENTER)
      return fail(resuming_ ? "ทำต่อไม่ได้: ECU ไม่ยอมเข้าโหมดแฟลช (ปิด-เปิดกุญแจ แล้วลองใหม่)" : "ECU ไม่ยอมเข้าโหมดแฟลช");
    if (resuming_) {
      // Erase from the first attempt still holds (flash is non-volatile). Write on from the failed block.
      if (batteryHook && !batteryHook()) return fail("แบตเตอรี่ต่ำ ยังไม่ได้ทำต่อ (ยังไม่ได้เขียนเพิ่ม)");
      imgFile();
      if (!file_) return fail("เปิดไฟล์ภาพแฟลชไม่ได้");
      done = resumeAt_;
      setStage("write");
      setMsg("ทำต่อจากจุดที่ล้ม");
      phase = Phase::Write;
      return;
    }
    setStage("erase");
    setMsg("กำลังลบแฟลช (รอสักครู่ ห้ามถอดไฟ)");
    phase = Phase::Erase;
  }

  void doErase() {
    // H2: re-check the battery with a fresh reading right before the point of no return.
    if (batteryHook && !batteryHook()) return fail("แบตเตอรี่ต่ำ/ไม่มีข้อมูล ยกเลิกก่อนลบ (ยังไม่ได้ลบ)");
    uint8_t out[16];
    size_t n = 0;
    const uint8_t d[1] = {cfg::SUB_ERASE};
    erased_ = true;  // from here on the ECU may be blank, even if the request fails
    if (!k_.request(cfg::CMD_FLASH_SESSION, d, 1, out, n, cfg::ERASE_TIMEOUT_MS) || n < 2 || out[1] != cfg::SUB_ERASE)
      return fail("ลบแฟลชล้มเหลว! ใช้ Recovery ทันที");
    imgFile();
    if (!file_) return fail("เปิดไฟล์ภาพแฟลชไม่ได้");
    done = 0;
    setStage("write");
    setMsg(recovery_ ? "Recovery: เขียนบล็อก 64 ไบต์ (Safe-Speed)" : "กำลังแฟลชลงกล่อง");
    phase = Phase::Write;
  }

  void imgFile() { file_ = LittleFS.open(imgPath_, "r"); }

  void doWrite() {
    uint32_t n = total - done;
    if (n > blk_) n = blk_;
    uint8_t d[5 + 128];
    d[0] = done >> 16; d[1] = done >> 8; d[2] = done; d[3] = n;
    if (!file_.seek(done, SeekSet) || (uint32_t)file_.read(d + 4, n) != n) return fail("อ่านไฟล์ภาพแฟลชไม่สำเร็จ");
    uint8_t out[16];
    size_t len = 0;
    if (!tx(cfg::CMD_WRITE_BLOCK, d, 4 + n, out, len) || len < 2 || out[0] != cfg::CMD_WRITE_BLOCK || out[1] != 0x00) {
      char b[160];
      snprintf(b, sizeof(b), "เขียนล้มเหลวที่ 0x%06lX — ใช้ Recovery ทันที", (unsigned long)done);
      return fail(b);
    }
    done += n;
    if (batteryHook && (done / blk_) % 16 == 0 && done < total && !batteryHook())
      return fail("แบตเตอรี่ตกระหว่างเขียน! ใช้ Recovery ทันที");
    if (done >= total) {
      file_.close();
      beginVerify();
    }
  }

  // H3: read the whole image back and compare before declaring success.
  void beginVerify() {
    file_ = LittleFS.open(imgPath_, "r");
    if (!file_) return fail("เปิดไฟล์ภาพเพื่อตรวจสอบไม่ได้ ใช้ Recovery");
    done = 0;
    setStage("verify");
    setMsg("ตรวจสอบข้อมูลในกล่องหลังเขียน (อ่านกลับ)");
    phase = Phase::Verify;
  }

  void doVerify() {
    uint32_t n = total - done;
    if (n > blk_) n = blk_;
    uint8_t d[4] = {(uint8_t)(done >> 16), (uint8_t)(done >> 8), (uint8_t)done, (uint8_t)n};
    uint8_t out[250];
    size_t len = 0;
    if (!tx(cfg::CMD_READ_BLOCK, d, 4, out, len) || len != n + 1 || out[0] != cfg::CMD_READ_BLOCK) {
      char b[160];
      snprintf(b, sizeof(b), "ตรวจสอบหลังเขียนล้มเหลวที่ 0x%06lX (อ่านกลับไม่ได้) ใช้ Recovery", (unsigned long)done);
      return fail(b);
    }
    uint8_t ref[128];
    if (!file_.seek(done, SeekSet) || (uint32_t)file_.read(ref, n) != n) return fail("อ่านไฟล์ภาพเพื่อเทียบไม่สำเร็จ");
    if (memcmp(ref, out + 1, n) != 0) {
      char b[160];
      snprintf(b, sizeof(b), "ข้อมูลในกล่องไม่ตรงกับไฟล์ที่ 0x%06lX ใช้ Recovery", (unsigned long)done);
      return fail(b);
    }
    done += n;
    if (done >= total) {
      file_.close();
      setStage("finish");
      setMsg("ปิดโหมดแฟลช / รีเซ็ต ECU");
      phase = Phase::Finish;
    }
  }

  void doFinish() {
    uint8_t out[16];
    size_t n = 0;
    const uint8_t d[1] = {cfg::SUB_FINISH};
    k_.request(cfg::CMD_FLASH_SESSION, d, 1, out, n, 1500);  // ECU may reset without answering
    done = total;
    resumable_ = false;
    // Only reached after Verify passed. A silent FINISH only means the ECU reset itself.
    setMsg(recovery_ ? "กู้ชีพกล่องสำเร็จ (ตรวจสอบแล้ว)" : "แฟลชสำเร็จ (ตรวจสอบแล้ว)");
    state = JobState::Done;
    phase = Phase::End;
  }
};
