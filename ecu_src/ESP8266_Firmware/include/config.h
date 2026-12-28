// MotorBoy ECU Ecosystem - central firmware configuration
#pragma once
#include <Arduino.h>

#ifndef MOTORBOY_VERSION
#define MOTORBOY_VERSION "@@VERSION@@"
#endif

namespace cfg {

// ---------- Wi-Fi ----------
constexpr uint8_t  WIFI_CHANNEL   = 6;
constexpr bool     WIFI_HIDDEN    = true;   // Hidden SSID
constexpr uint8_t  WIFI_MAX_CLIENTS = 2;

// ---------- K-Line (Honda ISO 9141-2 style, 10400 bps, 8N1) ----------
// UART0 is swapped to GPIO15 (TX) / GPIO13 (RX) with Serial.swap().
constexpr uint32_t KLINE_BAUD        = 10400;
// Wake-up pulse: one 0x00 byte (start bit + 8 zero bits = 9 bit-times LOW).
// 9 bits @129 baud = 69.77 ms LOW, then stop bit + settle = ~120 ms HIGH.
constexpr uint32_t WAKE_BAUD         = 129;
constexpr uint16_t WAKE_HIGH_MS      = 112;
constexpr bool     ECHO_EXPECTED     = true;  // K-line transceiver echoes TX into RX
constexpr uint16_t RESP_TIMEOUT_MS   = 120;
constexpr uint16_t BYTE_TIMEOUT_MS   = 60;

constexpr uint8_t  ECU_ADDR   = 0x72;  // tester -> ECU header
constexpr uint8_t  ECU_REPLY  = 0x02;  // ECU -> tester header
constexpr uint8_t  INIT_ADDR  = 0xFE;  // init frame header

// ---------- Standard diagnostic commands ----------
constexpr uint8_t  CMD_ID_REQ    = 0x00;  // 72 05 00 F0 99
constexpr uint8_t  CMD_TABLE     = 0x71;  // 72 05 71 <table> cs
constexpr uint8_t  CMD_DTC_READ  = 0x74;
constexpr uint8_t  CMD_DTC_CLEAR = 0x05;
constexpr uint8_t  TABLE_ENGINE  = 0x11;  // RPM TPS BAT ECT ...
constexpr uint8_t  TABLE_O2_IGN  = 0x17;  // O2 IGN INJ ...

// ---------- MotorBoy block protocol (kernel-resident flash access) ----------
// These opcodes are used for Flash read / write. They must match the kernel /
// bootloader running on the target ECU. Change here only.
constexpr uint8_t  CMD_FLASH_SESSION = 0x7B;
constexpr uint8_t  SUB_ENTER  = 0x00;
constexpr uint8_t  SUB_ERASE  = 0x01;
constexpr uint8_t  SUB_FINISH = 0x02;
constexpr uint8_t  SUB_INFO   = 0x03;     // reply: 7B 03 <sizeKB hi> <sizeKB lo>
constexpr uint8_t  CMD_READ_BLOCK  = 0x7C; // 7C a2 a1 a0 len        -> 7C data...
constexpr uint8_t  CMD_WRITE_BLOCK = 0x7D; // 7D a2 a1 a0 len data.. -> 7D 00 (ack)

constexpr uint16_t NORMAL_BLOCK = 128;
constexpr uint16_t SAFE_BLOCK   = 64;     // Recovery Mode: 64-byte safe-speed block
constexpr uint16_t SAFE_GAP_US  = 2000;   // inter-byte gap in recovery mode
constexpr uint8_t  NORMAL_RETRY = 3;
constexpr uint8_t  SAFE_RETRY   = 6;
constexpr uint32_t ERASE_TIMEOUT_MS = 45000;

// ---------- Battery gates (ECU side, volts) ----------
constexpr float BAT_READY_V = 12.1f;  // > ready
constexpr float BAT_CRIT_V  = 11.5f;  // <= critical : flashing forbidden

// ---------- Write gate ----------
// false = the box refuses every ECU write (WRITE and RECOVERY) with HTTP 403. Keep false until the
// write path is bench-tested against a real ECU. Read/backup and checksum stay available.
constexpr bool FLASH_WRITE_ENABLED = false;

// ---------- Files ----------
constexpr char F_UPLOAD[] = "/upload.bin";
constexpr char F_DUMP[]   = "/dump.bin";
constexpr char F_BACKUP[] = "/backup_orig.bin";
constexpr char F_MAP[]    = "/livemap.json";

}  // namespace cfg
