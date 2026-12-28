// Honda K-Line (ISO 9141-2 style) transport for ESP8266
#pragma once
#include <Arduino.h>
#include "config.h"

struct Beat {
  uint32_t seq;
  uint32_t t;     // millis() when the ECU answered
  uint16_t rtt;   // request -> full answer, ms
};

struct LinkStats {
  uint32_t ok = 0;
  uint32_t err = 0;
  uint32_t lastOkMs = 0;
  uint16_t lastRtt = 0;
  uint32_t seq = 0;
};

class KLine {
 public:
  static constexpr uint8_t RING = 32;
  LinkStats stats;
  Beat ring[RING];
  uint16_t byteGapUs = 0;
  void (*idleHook)() = nullptr;

  void begin() {
    Serial.setRxBufferSize(1024);
    Serial.begin(cfg::KLINE_BAUD, SERIAL_8N1);
    Serial.swap();  // UART0 -> GPIO15 (TX) / GPIO13 (RX)
    Serial.setTimeout(20);
    drainRx();
  }

  void drainRx() {
    while (Serial.available()) Serial.read();
  }

  // 70 ms LOW / 120 ms HIGH wake-up pulse produced by the UART itself.
  void wake() {
    Serial.flush();
    Serial.updateBaudRate(cfg::WAKE_BAUD);
    Serial.write((uint8_t)0x00);
    Serial.flush();
    waitMs(cfg::WAKE_HIGH_MS);
    Serial.updateBaudRate(cfg::KLINE_BAUD);
    delay(2);
    drainRx();
  }

  static uint8_t checksum(const uint8_t* b, size_t n) {
    uint8_t s = 0;
    for (size_t i = 0; i < n; i++) s += b[i];
    return (uint8_t)(0x100 - s);
  }

  // Build + send a frame, then read ECU answer. out = payload without header/len/checksum.
  // out is a fixed-size array: its length is the capacity, so an oversized ECU
  // answer is rejected instead of overrunning the caller's buffer (H4).
  template <size_t N>
  bool request(uint8_t cmd, const uint8_t* data, size_t n, uint8_t (&out)[N], size_t& outLen,
               uint32_t timeoutMs = cfg::RESP_TIMEOUT_MS, uint8_t hdr = cfg::ECU_ADDR) {
    outLen = 0;
    if (n > 240) return false;
    uint8_t f[250];
    f[0] = hdr;
    f[1] = (uint8_t)(n + 4);
    f[2] = cmd;
    if (n) memcpy(f + 3, data, n);
    f[3 + n] = checksum(f, 3 + n);
    return exchange(f, 4 + n, out, N, outLen, timeoutMs);
  }

  // Full ECU initialisation: wake + FE 04 72 8C + 72 05 00 F0 99
  bool initEcu(uint8_t* id, size_t& idLen) {
    idLen = 0;
    wake();
    uint8_t out[64];
    size_t n = 0;
    // 1) FE 04 72 8C   -> 02 04 00 FA
    uint8_t f1[4] = {cfg::INIT_ADDR, 0x04, cfg::ECU_ADDR, 0};
    f1[3] = checksum(f1, 3);
    if (!exchange(f1, 4, out, sizeof(out), n, 400)) return false;
    // 2) 72 05 00 F0 99 -> ECU identification
    const uint8_t d[1] = {0xF0};
    if (!request(cfg::CMD_ID_REQ, d, 1, out, n, 300)) return false;
    idLen = n > 16 ? 16 : n;
    memcpy(id, out, idLen);
    return true;
  }

  // Read a live table (0x11 / 0x17). out receives the data bytes after [cmd, table].
  bool readTable(uint8_t table, uint8_t* out, size_t& len) {
    uint8_t p[96];  // answer > 96 bytes is rejected by request()
    size_t n = 0;
    len = 0;
    if (!request(cfg::CMD_TABLE, &table, 1, p, n)) return false;
    if (n < 2 || p[0] != cfg::CMD_TABLE || p[1] != table) {
      stats.err++;
      return false;
    }
    len = n - 2;
    memcpy(out, p + 2, len);
    return true;
  }

  uint8_t beatsSince(uint32_t since, Beat* dst, uint8_t maxN) const {
    uint8_t c = 0;
    uint32_t first = stats.seq > RING ? stats.seq - RING + 1 : 1;
    if (since + 1 > first) first = since + 1;
    for (uint32_t s = first; s <= stats.seq && c < maxN; s++) dst[c++] = ring[s % RING];
    return c;
  }

 private:
  void waitMs(uint32_t ms) {
    uint32_t t0 = millis();
    while (millis() - t0 < ms) {
      if (idleHook) idleHook();
      yield();
    }
  }

  bool readByte(uint8_t& b, uint32_t to) {
    uint32_t t0 = millis();
    while (!Serial.available()) {
      if (millis() - t0 > to) return false;
      if (idleHook) idleHook();
      yield();
    }
    b = (uint8_t)Serial.read();
    return true;
  }

  bool exchange(const uint8_t* f, size_t len, uint8_t* out, size_t cap, size_t& outLen, uint32_t timeoutMs) {
    uint32_t t0 = millis();
    drainRx();
    for (size_t i = 0; i < len; i++) {
      Serial.write(f[i]);
      if (byteGapUs) {
        Serial.flush();
        delayMicroseconds(byteGapUs);
      }
    }
    Serial.flush();
    if (cfg::ECHO_EXPECTED) {
      for (size_t i = 0; i < len; i++) {
        uint8_t e;
        if (!readByte(e, 40 + (byteGapUs / 1000) * 2) || e != f[i]) {
          stats.err++;
          return false;  // bus collision or no echo
        }
      }
    }
    uint8_t r[250];
    if (!readByte(r[0], timeoutMs)) { stats.err++; return false; }
    if (!readByte(r[1], cfg::BYTE_TIMEOUT_MS)) { stats.err++; return false; }
    size_t total = r[1];
    if (total < 4 || total > sizeof(r)) { stats.err++; return false; }
    for (size_t i = 2; i < total; i++) {
      if (!readByte(r[i], cfg::BYTE_TIMEOUT_MS)) { stats.err++; return false; }
    }
    uint8_t sum = 0;
    for (size_t i = 0; i < total; i++) sum += r[i];
    if (sum != 0 || r[0] != cfg::ECU_REPLY) { stats.err++; return false; }
    outLen = total - 3;
    if (outLen > cap) { stats.err++; outLen = 0; return false; }  // H4: never overrun the caller
    memcpy(out, r + 2, outLen);
    uint32_t now = millis();
    stats.ok++;
    stats.lastOkMs = now;
    stats.lastRtt = (uint16_t)min<uint32_t>(now - t0, 65000);
    stats.seq++;
    ring[stats.seq % RING] = {stats.seq, now, stats.lastRtt};
    return true;
  }
};
