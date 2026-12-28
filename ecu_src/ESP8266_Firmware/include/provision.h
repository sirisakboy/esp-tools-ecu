// Per-device secrets: Wi-Fi SSID / password and the app token.
//
// Nothing secret is compiled into the firmware image, so a released .bin can be published.
// Secrets live in the EEPROM sector (flash 0x405FB000, the sector after LittleFS). That sector is separate from LittleFS,
// so an LittleFS OTA (UI update) does not erase them. Factory setup writes /setup.json into
// LittleFS (one-time setup code printed on the box). The app sends the code once; the device
// then generates the secrets, stores them, deletes /setup.json and reboots.
#pragma once
#include <Arduino.h>
#include <EEPROM.h>
#include <LittleFS.h>
#include <stddef.h>
#include <ctype.h>
#include <string.h>

namespace prov {

static const char* kSetupFile = "/setup.json";
static const char* kSetupSsid = "MB-SETUP";  // open AP used only until setup is done
static const uint32_t kMagic = 0x4D424B31UL;  // "MBK1"

struct Record {
  uint32_t magic;
  char ssid[33];
  char pass[65];
  char token[65];
  uint32_t crc;
};

struct Secrets {
  String ssid, pass, token;
};

static bool ready = false;  // true once the EEPROM record is valid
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

inline bool loadSecrets() {
  EEPROM.begin(sizeof(Record));
  Record r;
  EEPROM.get(0, r);
  ready = false;
  if (r.magic != kMagic) return false;
  if (crc32(reinterpret_cast<const uint8_t*>(&r), offsetof(Record, crc)) != r.crc) return false;
  r.ssid[32] = r.pass[64] = r.token[64] = 0;
  cur.ssid = r.ssid;
  cur.pass = r.pass;
  cur.token = r.token;
  ready = cur.token.length() >= 32 && cur.ssid.length() > 0;
  return ready;
}

inline bool saveSecrets(const Secrets& s) {
  if (s.ssid.length() > 32 || s.pass.length() < 8 || s.pass.length() > 63 || s.token.length() < 32 || s.token.length() > 64) return false;
  Record r;
  memset(&r, 0, sizeof(r));
  r.magic = kMagic;
  strncpy(r.ssid, s.ssid.c_str(), 32);
  strncpy(r.pass, s.pass.c_str(), 64);
  strncpy(r.token, s.token.c_str(), 64);
  r.crc = crc32(reinterpret_cast<const uint8_t*>(&r), offsetof(Record, crc));
  EEPROM.begin(sizeof(Record));
  EEPROM.put(0, r);
  if (!EEPROM.commit()) return false;
  return loadSecrets();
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
  String out;
  while (out.length() < n) {
    uint32_t v = hwRandom();
    out += alphabet[v % (sizeof(alphabet) - 1)];
  }
  return out;
}

inline Secrets generate() {
  Secrets s;
  s.ssid = "MB-" + randomHex(8);
  s.pass = randomPass(16);
  s.token = randomHex(32);
  return s;
}

// Setup code: stored by the factory build as {"code":"XXXX-XXXX"}. Compared case-insensitively,
// ignoring '-' and spaces.
inline String normalizeCode(const String& in) {
  String out;
  for (size_t i = 0; i < in.length(); i++) {
    char c = in[i];
    if (c == '-' || c == ' ') continue;
    out += (char)toupper(c);
  }
  return out;
}

#ifdef MB_DEMO
// Demo build only: a fixed, public setup code and no setup.json, so a demo board can be
// provisioned after a plain USB flash. Never used by a real firmware.
static const char* kDemoCode = "DEMO2026";
inline bool setupPending() { return !ready; }
#else
inline bool setupPending() { return LittleFS.exists(kSetupFile); }
#endif

inline bool codeMatchesFile(const String& entered) {
  File f = LittleFS.open(kSetupFile, "r");
  if (!f) return false;
  String body = f.readString();
  f.close();
  int k = body.indexOf("\"code\"");
  if (k < 0) return false;
  int q1 = body.indexOf('"', body.indexOf(':', k) + 1);
  if (q1 < 0) return false;
  int q2 = body.indexOf('"', q1 + 1);
  if (q2 < 0) return false;
  String want = normalizeCode(body.substring(q1 + 1, q2));
  String got = normalizeCode(entered);
  if (want.length() < 6 || want.length() != got.length()) return false;
  uint8_t d = 0;
  for (size_t i = 0; i < want.length(); i++) d |= (uint8_t)(want[i] ^ got[i]);
  return d == 0;
}

inline bool codeMatches(const String& entered) {
#ifdef MB_DEMO
  return normalizeCode(entered) == kDemoCode;
#else
  return codeMatchesFile(entered);
#endif
}

}  // namespace prov
