#pragma once
// Box modes and the command table. This file is the single source of truth in firmware.
// The spec for people is docs/BOX_MODES.md. Change both together; tests/firmware_host (scenario J) checks the table.
//
// Every command handler asks gate(cmd) first. If the current mode does not allow the command, the box
// answers 409 with the reason. The status JSON publishes "mode" and "allowed" so the UI uses the same rules.
#include "ecu_flash.h"

namespace box {

enum class Mode : uint8_t {
  Idle,          // no job running; ECU link may be up or down
  Reading,       // dump, or flash Info/Backup: only reads the ECU. Not in flash mode yet.
  FlashSession,  // flash Enter..Finish: the ECU is (or may be) in flash mode. Critical, never interrupt.
  WriteFailed,   // a write failed after the erase at a known block. Resume is possible.
  Stuck,         // failed after the erase and resume is not possible (erase, verify, or resume state lost).
  Ota,           // firmware upload (/update) in progress. The box reboots at the end.
};

enum class Cmd : uint8_t {
  Status,       // GET /api/status (always allowed)
  MapGet,       // GET /api/map (always allowed, read only)
  Connect,      // POST /api/connect (probe the ECU)
  Live,         // POST /api/livemode?on=1 (turning live OFF is always allowed)
  DtcRead,      // GET /api/dtc
  DtcClear,     // POST /api/dtc/clear
  Checksum,     // POST /api/checksum?mode=analyze (read only)
  ChecksumFix,  // POST /api/checksum?mode=fix (changes the upload file)
  Upload,       // POST /api/upload (replaces the upload file)
  MapSet,       // POST /api/map (changes the saved map)
  DumpStart,    // POST /api/dump/start
  FlashStart,   // POST /api/flash/start (also recovery=1). Handler gates still apply: write gate, battery, file, link.
  FlashResume,  // POST /api/flash/resume
  Abort,        // POST /api/abort
  Dismiss,      // POST /api/job/dismiss
  Download,     // GET /api/download (read only)
  Ota,          // POST /update (reboots the box)
};

constexpr size_t CMD_COUNT = 17;

// The mode of the box, from the job state and the OTA flag.
inline Mode modeOf(const FlashJob& j, bool ota) {
  if (ota) return Mode::Ota;
  if (j.busy()) return j.readingPhase() ? Mode::Reading : Mode::FlashSession;
  if (j.resumable()) return Mode::WriteFailed;
  if (j.state == JobState::Failed && j.erased()) return Mode::Stuck;
  return Mode::Idle;
}

inline const char* modeName(Mode m) {
  switch (m) {
    case Mode::Idle: return "idle";
    case Mode::Reading: return "reading";
    case Mode::FlashSession: return "flash_session";
    case Mode::WriteFailed: return "write_failed";
    case Mode::Stuck: return "stuck";
    case Mode::Ota: return "ota";
  }
  return "?";
}

inline const char* cmdName(Cmd c) {
  switch (c) {
    case Cmd::Status: return "status";
    case Cmd::MapGet: return "map_get";
    case Cmd::Connect: return "connect";
    case Cmd::Live: return "live";
    case Cmd::DtcRead: return "dtc_read";
    case Cmd::DtcClear: return "dtc_clear";
    case Cmd::Checksum: return "checksum";
    case Cmd::ChecksumFix: return "checksum_fix";
    case Cmd::Upload: return "upload";
    case Cmd::MapSet: return "map_set";
    case Cmd::DumpStart: return "dump_start";
    case Cmd::FlashStart: return "flash_start";
    case Cmd::FlashResume: return "flash_resume";
    case Cmd::Abort: return "abort";
    case Cmd::Dismiss: return "dismiss";
    case Cmd::Download: return "download";
    case Cmd::Ota: return "ota";
  }
  return "?";
}

// THE TABLE. Read it row by row; the mode columns are in the order Idle, Reading, FlashSession, WriteFailed, Stuck, Ota.
inline bool allowed(Mode m, Cmd c) {
  switch (c) {
    case Cmd::Status:      return true;
    case Cmd::MapGet:      return true;
    case Cmd::Connect:     return m == Mode::Idle || m == Mode::Stuck;
    case Cmd::Live:        return m == Mode::Idle;
    case Cmd::DtcRead:     return m == Mode::Idle;
    case Cmd::DtcClear:    return m == Mode::Idle;
    case Cmd::Checksum:    return m == Mode::Idle || m == Mode::Reading || m == Mode::WriteFailed || m == Mode::Stuck;
    case Cmd::ChecksumFix: return m == Mode::Idle;
    case Cmd::Upload:      return m == Mode::Idle;
    case Cmd::MapSet:      return m == Mode::Idle;
    case Cmd::DumpStart:   return m == Mode::Idle;
    case Cmd::FlashStart:  return m == Mode::Idle;
    case Cmd::FlashResume: return m == Mode::WriteFailed;
    case Cmd::Abort:       return m == Mode::Reading;
    case Cmd::Dismiss:     return m == Mode::Idle;
    case Cmd::Download:    return m == Mode::Idle || m == Mode::WriteFailed || m == Mode::Stuck;
    case Cmd::Ota:         return m == Mode::Idle;
  }
  return false;
}

// Why a command is refused, in Thai, for the user.
inline const char* reason(Mode m, Cmd c) {
  switch (m) {
    case Mode::Reading:
      return "กำลังอ่าน ECU อยู่ ทำได้เฉพาะยกเลิก";
    case Mode::FlashSession:
      return "กำลังเข้าโหมดแฟลช/ลบ/เขียน/ตรวจ ECU ห้ามสั่งอื่น รอให้จบงาน (ห้ามปิดกุญแจ)";
    case Mode::WriteFailed:
      return "การเขียนล้มกลางทาง: ทำได้เฉพาะ 'ทำต่อจากจุดที่ล้ม' หรือดาวน์โหลดไฟล์ ห้ามเริ่มใหม่หรือเปลี่ยนไฟล์";
    case Mode::Stuck:
      return "ECU อาจอยู่ในสภาพไม่แน่นอนหลังลบ/ตรวจไม่ผ่าน: ห้ามสั่งการอื่น (ยังไม่มีขั้นกู้คืนอัตโนมัติ) ดูไฟล์หรือเชื่อมต่อเพื่อตรวจได้เท่านั้น";
    case Mode::Ota:
      return "กำลังอัปเดตเฟิร์มแวร์ รอให้จบ";
    case Mode::Idle:
      if (c == Cmd::Abort) return "ไม่มีงานให้ยกเลิก";
      if (c == Cmd::FlashResume) return "ไม่มีการเขียนที่ล้มกลางทางให้ทำต่อ";
      return "คำสั่งนี้ไม่อนุญาตในสถานะปัจจุบัน";
  }
  return "คำสั่งนี้ไม่อนุญาตในสถานะปัจจุบัน";
}

}  // namespace box
