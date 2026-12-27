// Live-data decoding (Table 0x11 / 0x17) with a runtime-editable calibration map.
// Calibration persists in /livemap.json so offsets can be tuned per ECU model
// through POST /api/map without re-flashing the firmware.
#pragma once
#include <Arduino.h>
#include <ArduinoJson.h>
#include <LittleFS.h>
#include "config.h"

namespace live {

enum Ch : uint8_t { RPM, TPS, BAT, ECT, O2, IGN, INJ, N };

static const char* const KEYS[N] = {"rpm", "tps", "bat", "ect", "o2", "ign", "inj"};

struct Cal {
  uint8_t table;
  uint8_t off;
  uint8_t len;
  float scale;
  float bias;
};

struct Data {
  Cal cal[N] = {
      {cfg::TABLE_ENGINE, 2, 2, 0.25f, 0.0f},      // RPM = raw16 / 4
      {cfg::TABLE_ENGINE, 4, 1, 0.4902f, -11.76f},  // TPS % = (raw-24)/2.04
      {cfg::TABLE_ENGINE, 9, 1, 0.1f, 0.0f},        // BAT V
      {cfg::TABLE_ENGINE, 6, 1, 1.0f, -40.0f},      // ECT C
      {cfg::TABLE_O2_IGN, 2, 1, 0.0196f, 0.0f},     // O2 V
      {cfg::TABLE_O2_IGN, 4, 1, 0.5f, -16.0f},      // IGN deg
      {cfg::TABLE_O2_IGN, 6, 2, 0.004f, 0.0f},      // INJ ms
  };
  float val[N] = {0};
  bool has[N] = {false};

  void decode(uint8_t table, const uint8_t* d, size_t n) {
    for (uint8_t i = 0; i < N; i++) {
      if (cal[i].table != table) continue;
      if ((size_t)cal[i].off + cal[i].len > n) continue;
      uint32_t raw = 0;
      for (uint8_t k = 0; k < cal[i].len; k++) raw = (raw << 8) | d[cal[i].off + k];
      val[i] = raw * cal[i].scale + cal[i].bias;
      has[i] = true;
    }
  }

  void load() {
    File f = LittleFS.open(cfg::F_MAP, "r");
    if (!f) return;
    DynamicJsonDocument doc(1536);
    if (deserializeJson(doc, f) == DeserializationError::Ok) apply(doc.as<JsonObjectConst>());
    f.close();
  }

  void apply(JsonObjectConst o) {
    for (uint8_t i = 0; i < N; i++) {
      JsonObjectConst c = o[KEYS[i]];
      if (c.isNull()) continue;
      cal[i].table = c["t"] | cal[i].table;
      cal[i].off = c["o"] | cal[i].off;
      uint8_t l = c["l"] | cal[i].len;
      cal[i].len = (l == 1 || l == 2) ? l : cal[i].len;
      cal[i].scale = c["s"] | cal[i].scale;
      cal[i].bias = c["b"] | cal[i].bias;
    }
  }

  void toJson(JsonObject o) const {
    for (uint8_t i = 0; i < N; i++) {
      JsonObject c = o.createNestedObject(KEYS[i]);
      c["t"] = cal[i].table;
      c["o"] = cal[i].off;
      c["l"] = cal[i].len;
      c["s"] = cal[i].scale;
      c["b"] = cal[i].bias;
    }
  }

  bool save() const {
    File f = LittleFS.open(cfg::F_MAP, "w");
    if (!f) return false;
    DynamicJsonDocument doc(1536);
    toJson(doc.to<JsonObject>());
    serializeJson(doc, f);
    f.close();
    return true;
  }
};

}  // namespace live
