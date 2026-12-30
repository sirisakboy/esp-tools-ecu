// Test-only EEPROM mock for provision.h (host harness). Values are kept in RAM.
#pragma once
#include <cstdint>
#include <cstring>
#include <vector>

class EEPROMClass {
 public:
  std::vector<uint8_t> mem;
  bool begin(size_t sz) {
    if (mem.size() < sz) mem.resize(sz, 0xFF);
    return true;
  }
  template <typename T>
  T& get(int addr, T& v) {
    memcpy(&v, mem.data() + addr, sizeof(T));
    return v;
  }
  template <typename T>
  const T& put(int addr, const T& v) {
    if (mem.size() < addr + sizeof(T)) mem.resize(addr + sizeof(T), 0);
    memcpy(mem.data() + addr, &v, sizeof(T));
    return v;
  }
  bool commit() { return true; }
  uint8_t read(int i) { return mem[i]; }
  void write(int i, uint8_t b) { mem[i] = b; }
  void end() {}
};
extern EEPROMClass EEPROM;
