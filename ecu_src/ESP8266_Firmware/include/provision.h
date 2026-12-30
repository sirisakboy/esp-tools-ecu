// Per-device secrets: app token + Wi-Fi configuration (v2, provisioned over USB/OTG).
//
// Nothing secret is compiled into the firmware image, so a released .bin can be published.
// Secrets live in the EEPROM sector (flash 0x405FB000, the sector after LittleFS). That sector
// is separate from LittleFS, so a LittleFS OTA (UI update) does not erase them.
//
// Provisioning model (v2 - "MBK2" record):
//   * A factory device (no valid EEPROM record) speaks ONLY on the USB port (UART0, 115200).
//     The Android app provisions it over OTG (protocol: PROVISIONING_OTG.md at the repo root).
//     There is no setup.json, no one-time setup code and no "MB-SETUP" open AP any more.
//   * During provisioning the app picks the Wi-Fi role of the box:
//       auto = the box broadcasts its own AP *and* joins the user's Wi-Fi (STA) - default
//       ap   = the box broadcasts its own AP only  (ตัวส่ง)
//       sta  = the box joins the user's Wi-Fi only (ตัวรับ)
//   * The device generates its own token (32 hex chars) at first provisioning.
//     Re-configuring Wi-Fi or factory reset over OTG on a provisioned device requires the
//     current token, so plugging a stolen box into another phone cannot wipe/reclaim it.
//   * A corrupted or missing record simply means "factory state" again: the box is
//     re-provisionable over OTG (fixes the old locked-out-forever failure mode).
#pragma once
#include <Arduino.h>
#include <EEPROM.h>
#include <stddef.h>
#include <string.h>

namespace prov {

enum WifiMode : uint8_t { MODE_AUTO = 0, MODE_AP = 1, MODE_STA = 2 };

static const uint32_t kMagic = 0x4D424B32UL;  // "MBK2"

struct Record {
  uint32_t magic;
  uint8_t wifiMode;
  uint8_t apHidden;
  char apSsid[33];
  char apPass[65];
  char staSsid[33];
  char staPass[65];
  char token[65];
  uint32_t crc;
};

struct Secrets {
  String apSsid, apPass, staSsid, staPass, token;
  uint8_t wifiMode = MODE_AUTO;
  bool apHidden = true;
};

static bool ready = false;  // true once the EEPROM record is valid (token present)
static Secrets cur;

inline uint32_t crc32(const uint8_t* d, size_t n) {
  uint32_t c = 0xFFFFFFFFUL;
  for (size_t i = 0; i < n; i++) {
    c ^= d[i];
    for (int k = 0; k < 8; k++) c = (c >> 1) ^ (0xEDB88320UL & (0UL - (c & 1UL)));
  }
  return ~c;
}

inline uint32_t hwRandom() {  // ESP8266 hardware RNG register
  return *reinterpret_cast<volatile uint32_t*>(0x3FF20E44UL);
}

// Random values from the hardware RNG (SSID suffix, Wi-Fi password, app token).
inline String randomHex(size_t n) {
  String out;
  const char* hex = "0123456789abcdef";
  while (out.length() < n) {
    uint32_t v = hwRandom();
    for (int i = 0; i < 8 && out.length() < n; i++, v >>= 4) out += hex[v & 0xF];
  }
  return out;
}

inline String randomPass(size_t n) {
  static const char alphabet[] = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  const uint32_t m = (uint32_t)(sizeof(alphabet) - 1);            // 55
  const uint32_t lim = (uint32_t)((0x100000000ULL / m) * m) - 1;  // largest v with v % m unbiased
  String out;
  while (out.length() < n) {
    uint32_t v = hwRandom();
    if (v > lim) continue;  // rejection sampling: no modulo bias
    out += alphabet[v % m];
  }
  return out;
}

inline Secrets generate() {
  Secrets s;
  s.apSsid = "MB-" + randomHex(8);
  s.apPass = randomPass(16);
  s.token = randomHex(32);
  s.wifiMode = MODE_AUTO;
  s.apHidden = true;
  return s;
}

inline bool loadSecrets() {
  EEPROM.begin(sizeof(Record));
  Record r;
  EEPROM.get(0, r);
  ready = false;
  if (r.magic != kMagic) return false;
  if (crc32(reinterpret_cast<const uint8_t*>(&r), offsetof(Record, crc)) != r.crc) return false;
  r.apSsid[32] = r.apPass[64] = r.staSsid[32] = r.staPass[64] = r.token[64] = 0;
  cur.apSsid = r.apSsid;
  cur.apPass = r.apPass;
  cur.staSsid = r.staSsid;
  cur.staPass = r.staPass;
  cur.token = r.token;
  cur.wifiMode = (r.wifiMode <= (uint8_t)MODE_STA) ? (uint8_t)r.wifiMode : (uint8_t)MODE_AUTO;
  cur.apHidden = r.apHidden != 0;
  ready = cur.token.length() >= 32;
  return ready;
}

// Validation depends on the Wi-Fi role:
//   AP / AUTO : the box broadcasts its own network -> AP credentials required
//   STA       : the box joins an existing network  -> STA credentials required
//   any       : a configured STA network always needs a password (open networks unsupported)
inline bool validForSave(const Secrets& s) {
  if (s.token.length() < 32 || s.token.length() > 64) return false;
  if (s.wifiMode > MODE_STA) return false;
  if (s.wifiMode != MODE_STA) {
    if (s.apSsid.length() == 0 || s.apSsid.length() > 32) return false;
    if (s.apPass.length() < 8 || s.apPass.length() > 63) return false;
  }
  if (s.wifiMode == MODE_STA && (s.staSsid.length() == 0 || s.staSsid.length() > 32)) return false;
  if (s.staSsid.length() > 0 && (s.staPass.length() < 8 || s.staPass.length() > 63)) return false;
  return true;
}

inline bool saveSecrets(const Secrets& s) {
  if (!validForSave(s)) return false;
  Record r;
  memset(&r, 0, sizeof(r));
  r.magic = kMagic;
  r.wifiMode = s.wifiMode;
  r.apHidden = s.apHidden ? 1 : 0;
  strncpy(r.apSsid, s.apSsid.c_str(), 32);
  strncpy(r.apPass, s.apPass.c_str(), 64);
  strncpy(r.staSsid, s.staSsid.c_str(), 32);
  strncpy(r.staPass, s.staPass.c_str(), 64);
  strncpy(r.token, s.token.c_str(), 64);
  r.crc = crc32(reinterpret_cast<const uint8_t*>(&r), offsetof(Record, crc));
  EEPROM.begin(sizeof(Record));
  EEPROM.put(0, r);
  if (!EEPROM.commit()) return false;
  return loadSecrets();
}

// Factory reset: clear the record; after the reboot the device is a factory box again
// and can only be reached through the OTG provisioning protocol.
inline void wipe() {
  Record r;
  memset(&r, 0, sizeof(r));
  EEPROM.begin(sizeof(Record));
  EEPROM.put(0, r);
  EEPROM.commit();
  ready = false;
  cur = Secrets();
}

inline const char* modeName(uint8_t m) {
  switch (m) {
    case MODE_AP: return "ap";
    case MODE_STA: return "sta";
    default: return "auto";
  }
}

inline bool modeFromName(const char* n, uint8_t& out) {
  if (!strcmp(n, "auto")) { out = MODE_AUTO; return true; }
  if (!strcmp(n, "ap")) { out = MODE_AP; return true; }
  if (!strcmp(n, "sta")) { out = MODE_STA; return true; }
  return false;
}

}  // namespace prov
