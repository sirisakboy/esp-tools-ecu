#pragma once
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <algorithm>
#include <vector>
#include <deque>
#include <string>
using std::min;
using std::max;
#define SERIAL_8N1 0
inline void strlcpy_(char* d, const char* s, size_t n) {
  size_t l = strlen(s);
  if (n) { size_t c = l < n - 1 ? l : n - 1; memcpy(d, s, c); d[c] = 0; }
}
#define strlcpy strlcpy_
uint32_t millis();
void delay(uint32_t ms);
void delayMicroseconds(uint32_t us);
void yield();

// K-line UART mock: every byte written is echoed back (ECHO_EXPECTED) and
// fed to the simulated ECU, which may queue an answer in rx.
void simTxByte(uint8_t b);
class SerialClass {
 public:
  std::deque<uint8_t> rx;
  void setRxBufferSize(size_t) {}
  void begin(uint32_t, int = 0) {}
  void swap() {}
  void setTimeout(uint32_t) {}
  void updateBaudRate(uint32_t) {}
  int available() { return (int)rx.size(); }
  int read() { if (rx.empty()) return -1; uint8_t b = rx.front(); rx.pop_front(); return b; }
  size_t write(uint8_t b) { rx.push_back(b); simTxByte(b); return 1; }  // echo first, then ECU answer
  void flush() {}
  void printf(...) {}
};
extern SerialClass Serial;
class String : public std::string {
 public:
  String() {}
  String(const char* s) : std::string(s) {}
  String(const std::string& s) : std::string(s) {}
  String& operator=(const char* s) { assign(s); return *this; }
};
