// Flash image size detection + checksum verification / repair
//
// Complement checksum scheme: the sum of ALL big-endian words in the image
// (including the stored checksum word located at the end of the image) must be
// 0 modulo 2^16 (SUM16) or 2^32 (SUM32).  Repair = store the two's complement of
// the sum of every other word into the last word.
#pragma once
#include <Arduino.h>
#include <LittleFS.h>
#include "config.h"

namespace ck {

enum Algo : uint8_t { AUTO = 0, SUM16 = 1, SUM32 = 2 };

struct Report {
  bool exists = false;
  bool sizeOk = false;
  size_t size = 0;
  bool valid16 = false;
  bool valid32 = false;
  bool valid = false;
  bool fixed = false;
  Algo algo = AUTO;
  uint32_t stored = 0;
  uint32_t expected = 0;
};

// Supported Honda flash sizes: 32KB .. 384KB
inline bool sizeSupported(size_t s) {
  static const uint16_t kb[] = {32, 48, 64, 96, 128, 192, 256, 384};
  for (uint8_t i = 0; i < sizeof(kb) / sizeof(kb[0]); i++)
    if (s == (size_t)kb[i] * 1024UL) return true;
  return false;
}

inline bool sumWords(File& f, size_t size, uint8_t wb, bool skipLast, uint32_t& out) {
  size_t end = skipLast ? size - wb : size;
  uint32_t sum = 0;
  size_t pos = 0;
  uint8_t buf[256];
  if (!f.seek(0, SeekSet)) return false;
  while (pos < end) {
    size_t n = end - pos;
    if (n > sizeof(buf)) n = sizeof(buf);
    if ((size_t)f.read(buf, n) != n) return false;
    if (wb == 2) {
      for (size_t i = 0; i < n; i += 2) sum += ((uint32_t)buf[i] << 8) | buf[i + 1];
    } else {
      for (size_t i = 0; i < n; i += 4)
        sum += ((uint32_t)buf[i] << 24) | ((uint32_t)buf[i + 1] << 16) | ((uint32_t)buf[i + 2] << 8) | buf[i + 3];
    }
    pos += n;
    yield();
  }
  out = (wb == 2) ? (sum & 0xFFFF) : sum;
  return true;
}

inline bool readStored(File& f, size_t size, uint8_t wb, uint32_t& v) {
  uint8_t b[4];
  if (!f.seek(size - wb, SeekSet)) return false;
  if (f.read(b, wb) != wb) return false;
  v = (wb == 2) ? (((uint32_t)b[0] << 8) | b[1])
                : (((uint32_t)b[0] << 24) | ((uint32_t)b[1] << 16) | ((uint32_t)b[2] << 8) | b[3]);
  return true;
}

inline bool analyze(const char* path, Report& r) {
  r = Report();
  File f = LittleFS.open(path, "r");
  if (!f) return false;
  r.exists = true;
  r.size = f.size();
  r.sizeOk = sizeSupported(r.size);
  if (!r.sizeOk) { f.close(); return true; }
  uint32_t total = 0;
  if (sumWords(f, r.size, 2, false, total)) r.valid16 = (total == 0);
  if (sumWords(f, r.size, 4, false, total)) r.valid32 = (total == 0);
  r.valid = r.valid16 || r.valid32;
  r.algo = r.valid16 ? SUM16 : (r.valid32 ? SUM32 : AUTO);
  uint8_t wb = (r.algo == SUM32) ? 4 : 2;
  readStored(f, r.size, wb, r.stored);
  f.close();
  return true;
}

// Which algorithm should be used for repairing "path"? Prefer the algorithm that
// the original backup satisfies; otherwise the one the image already satisfies; else SUM16.
inline Algo pickAlgo(const Report& img) {
  Report bk;
  if (analyze(cfg::F_BACKUP, bk) && bk.exists && bk.sizeOk && bk.size == img.size && bk.valid) return bk.algo;
  if (img.valid) return img.algo;
  return SUM16;
}

inline bool fix(const char* path, Algo want, Report& r) {
  if (!analyze(path, r) || !r.exists || !r.sizeOk) return false;
  Algo a = want == AUTO ? pickAlgo(r) : want;
  uint8_t wb = (a == SUM32) ? 4 : 2;
  File f = LittleFS.open(path, "r+");
  if (!f) return false;
  uint32_t partial = 0;
  if (!sumWords(f, r.size, wb, true, partial)) { f.close(); return false; }
  uint32_t comp = (wb == 2) ? ((0x10000UL - partial) & 0xFFFF) : (uint32_t)(0UL - partial);
  uint8_t b[4];
  if (wb == 2) { b[0] = comp >> 8; b[1] = comp; }
  else { b[0] = comp >> 24; b[1] = comp >> 16; b[2] = comp >> 8; b[3] = comp; }
  bool ok = f.seek(r.size - wb, SeekSet) && f.write(b, wb) == wb;
  f.flush();
  f.close();
  if (!ok) return false;
  bool changed = (r.stored != comp) || !r.valid;
  if (!analyze(path, r)) return false;
  r.fixed = changed && r.valid;
  r.expected = comp;
  return true;
}

}  // namespace ck
