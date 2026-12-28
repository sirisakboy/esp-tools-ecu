#pragma once
#include "Arduino.h"
#include <map>
#include <memory>
enum SeekMode { SeekSet = 0, SeekCur, SeekEnd };
struct Blob { std::vector<uint8_t> d; };
class File {
 public:
  File() {}
  File(std::shared_ptr<Blob> b, bool w) : b_(b), w_(w) {}
  explicit operator bool() const { return (bool)b_; }
  bool seek(uint32_t p, SeekMode = SeekSet) { if (!b_ || p > b_->d.size()) return false; pos_ = p; return true; }
  size_t read(uint8_t* buf, size_t n) {
    if (!b_) return 0;
    size_t a = b_->d.size() > pos_ ? b_->d.size() - pos_ : 0;
    n = std::min(n, a);
    memcpy(buf, b_->d.data() + pos_, n);
    pos_ += n;
    return n;
  }
  size_t write(const uint8_t* buf, size_t n) {
    if (!b_ || !w_) return 0;
    if (pos_ + n > b_->d.size()) b_->d.resize(pos_ + n);
    memcpy(b_->d.data() + pos_, buf, n);
    pos_ += n;
    return n;
  }
  int available() const { return b_ ? (int)(b_->d.size() - pos_) : 0; }
  size_t size() const { return b_ ? b_->d.size() : 0; }
  bool isDirectory() const { return false; }
  void flush() {}
  void close() { b_.reset(); }
 private:
  std::shared_ptr<Blob> b_;
  bool w_ = false;
  uint32_t pos_ = 0;
};
class LittleFSClass {
 public:
  std::map<std::string, std::shared_ptr<Blob>> files;
  File open(const char* p, const char* mode) {
    std::string k = p;
    if (mode[0] == 'w') { files[k] = std::make_shared<Blob>(); return File(files[k], true); }
    auto it = files.find(k);
    if (it == files.end()) return File();
    return File(it->second, mode[1] == '+');
  }
  bool exists(const char* p) { return files.count(p) > 0; }
  bool remove(const char* p) { return files.erase(p) > 0; }
};
extern LittleFSClass LittleFS;
