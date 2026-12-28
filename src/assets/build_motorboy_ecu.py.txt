#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_motorboy_ecu.py  --  MotorBoy ECU Ecosystem V4.1 builder
==============================================================

Creates the project tree, packs it into MotorBoy_ECU_Ecosystem_V4.1.zip and (optionally)
builds / uploads it. No Wi-Fi secret or app token is compiled into the firmware or the APK.
Each box gets a one-time SETUP CODE (data/setup.json on LittleFS, printed here and in
BUILD_INFO.txt). The app asks for that code once; the ECU then generates its own SSID,
Wi-Fi password and app token, stores them in EEPROM and deletes setup.json.

    python build_motorboy_ecu.py                       # generate folder + .zip
    python build_motorboy_ecu.py --build               # + pio run / buildfs / gradle assembleRelease
    python build_motorboy_ecu.py --build --upload      # + flash the ESP8266 (firmware + LittleFS)
    python build_motorboy_ecu.py --upload --port COM5  # explicit serial port

The setup code is re-used on the next run (until --new-secrets rotates it).

Only the Python standard library is required.
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import string
import subprocess
import sys
import zipfile
from datetime import datetime

VERSION = "4.1.0"
PACKAGE = "MotorBoy_ECU_Ecosystem_V4.1"
SETUP_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I: easy to read off the box
PIO_ENV = "nodemcuv2"

# --------------------------------------------------------------------------------------
# Embedded project files.  @@NAME@@ tokens are replaced at generation time.
# --------------------------------------------------------------------------------------
FILES = {
    'README.md': r'''# MotorBoy ECU Ecosystem V@@VERSION@@

แพ็กเกจเดียว 2 ส่วน:

| โฟลเดอร์ | หน้าที่ |
|---|---|
| `ESP8266_Firmware/` | PlatformIO (C++ / LittleFS 4M2M) — K-Line ISO 9141-2, Flash engine, Wi-Fi station (เราเตอร์บ้าน) + UDP discovery, OTA |
| `Android_App_Kotlin/` | แอป Native (minSdk 26) — เชื่อม Wi-Fi อัตโนมัติ, WebView เฉพาะแอป, Dual-OTA |
| `tools/make_ota_manifest.py` | สร้าง `manifest.json` สำหรับระบบอัปเดตผ่านอินเทอร์เน็ต |

**ไม่มีค่าลับใน firmware หรือ APK**
* `build_motorboy_ecu.py` สร้าง **รหัสตั้งค่าครั้งเดียว (SETUP CODE)** ต่อกล่อง → เขียนเป็น `data/setup.json` ใน LittleFS และพิมพ์ไว้ที่ `BUILD_INFO.txt` (ห้ามเผยแพร่)
* ครั้งแรกที่เปิดแอป แอปจะเชื่อม Wi-Fi `MB-SETUP` (เปิดชั่วคราว) แล้วส่งรหัสนี้พร้อมชื่อ/รหัส Wi-Fi บ้าน ไปที่ `POST /api/setup` ({"code","wifiSsid","wifiPass"})
* รีเซ็ต: กดค้างปุ่ม FLASH (GPIO0) 5 วินาที ลบ Wi-Fi บ้านและ token แต่เก็บรหัสตั้งค่าไว้ ทำให้กลับไปเปิด MB-SETUP ได้
* ECU เก็บชื่อ/รหัส Wi-Fi บ้าน และ Token (สุ่มเอง) และรหัสตั้งค่า (MBK3) ใน EEPROM (แยกจาก LittleFS จึงไม่หายตอน OTA) แล้วรีสตาร์ทเข้าเราเตอร์บ้าน
* ค้นหากล่องบน LAN: แอป broadcast `MOTORBOY?` UDP พอร์ต 47808 กล่องตอบ `MOTORBOY {json}` (ชื่อ เวอร์ชัน สถานะตั้งค่า IP) ไม่มีความลับในข้อความนี้
* แอปเก็บ Token ไว้ใน preferences ส่วนตัวของแอป (`allowBackup=false`) รหัส Wi-Fi บ้านไม่ถูกเก็บในแอป

## 1) ฮาร์ดแวร์

```
ESP8266 GPIO15 (TX)  ──► R1 1 kΩ ──► L9637D ขา 4 (TX)  |  R3 4.7 kΩ จากโหนดนี้ลง GND (ดึงลงตอนบูต)
ESP8266 GPIO13 (RX)  ◄── L9637D ขา 1 (RX)
L9637D ขา 6 (K) ──► R2 510 Ω 1 W ไป VS  และ ──► ขา K-Line ของ ECU Honda (ขั้วต่อ DLC)  |  C1 100 nF จาก VS ลง GND
12V สวิตช์กุญแจ ──► F1 1A slow-blow ──► จุดแยก ──► L9637D ขา 7 (VS) และบั๊กคอนเวอร์เตอร์ (อินพุต)
จุดแยก ──► D1 TVS SMBJ18A (ขาแคโทดอยู่ฝั่ง +12V) ──► GND  (TVS ต้องอยู่หลังฟิวส์)
บั๊กคอนเวอร์เตอร์ 3.3V ──► ESP8266 และ L9637D ขา 3 (VCC)  |  GND ร่วมกัน
VCC ของ L9637D รับได้ 3-7V ตาม datasheet แต่ในวงจรนี้เลือกใช้ 3.3V เพราะระดับสัญญาณ RX/TX อ้างอิงตาม VCC ถ้าใช้ VCC 5V สัญญาณ RX จะออกมาสูงใกล้ 5V ซึ่งเกินระดับที่ GPIO13 ของ ESP8266 รับได้ (TX จาก ESP ที่ 3.3V ยังสูงกว่าขั้นต่ำ 2.5V ของ datasheet จึงไม่ใช่ปัญหาหลัก)
ขา 3V3 ของ NodeMCU/D1 mini เป็นขาออกของตัวควบคุมแรงดันบนบอร์ด ไม่ใช่ขาเข้าที่ออกแบบไว้ การป้อน 3.3V เข้าขานี้ใช้ได้ในทางปฏิบัติ แต่ห้ามป้อนพร้อมกับ USB ทางที่ตรงกับการออกแบบคือป้อน 5V เข้าขา VIN/5V
บั๊กคอนเวอร์เตอร์ต้องทนอินพุตได้อย่างน้อย 35-40 V (ตอน TVS ทำงานอินพุตเห็นแรงดันสูงสุดประมาณ 29.2 V) และจ่ายกระแสอย่างน้อย 500 mA-1 A
⚠ L9637D ขา 8 คือ LI (ไม่ใช่ CEN) และขา 2 คือ LO — ดู docs/HARDWARE_PINS.md
```

* ใช้ L9637D เท่านั้น (ตาม datasheet ST) ถ้าเปลี่ยนชิป ต้องตรวจ pinout ใหม่
* ตัว transceiver ส่ง Echo ของ TX กลับมาที่ RX (`cfg::ECHO_EXPECTED = true`) เฟิร์มแวร์ตรวจ Echo ทุกเฟรม
* GPIO15 ต้องเป็น LOW ตอนบูต ECU อาจเห็นพัลส์ต่ำสั้น ๆ ตอนจ่ายไฟ — ควรจ่ายไฟบอร์ดให้บูตเสร็จก่อนต่อสาย K
* ใช้ `Serial1` (GPIO2) เป็นช่อง Debug เพราะ UART0 ถูกใช้โดย K-Line

## 2) ESP8266 Firmware

```bash
cd ESP8266_Firmware
pio run -t upload          # เฟิร์มแวร์
pio run -t uploadfs        # เว็บ UI (LittleFS: data/)
```

* Wi-Fi (หลังตั้งค่า): station เข้าเราเตอร์บ้าน (2.4 GHz เท่านั้น, ESP8266) IP ได้จาก DHCP ของเราเตอร์
* Wi-Fi (ตอนตั้งค่า): AP เปิด `MB-SETUP` ช่อง 6, IP `192.168.4.1`
* ความปลอดภัย: **ทุก Request** (รวมไฟล์สถิตและ `/update`) ต้องมี Header `X-MotorBoy-App: <token>`
  มิฉะนั้นตอบ `403 Forbidden` — ไม่รับ token ใน URL อีกแล้ว
* ยกเว้นเพียง `GET /api/setup/status` และ `POST /api/setup` (ใช้ได้เฉพาะตอนยังไม่ตั้งค่า; รหัสผิด 5 ครั้งล็อกจนกว่าจะรีสตาร์ท)
* Wake-up: ไบต์ `0x00` ที่ 129 baud = 69.8 ms LOW ตามด้วย ~120 ms HIGH แล้วกลับ 10400 bps
  จากนั้น `FE 04 72 8C` → `72 05 00 F0 99`
* Live data: Table `0x11` / `0x17` (RPM, TPS, BAT, ECT, O2, IGN, INJ) — ตัวแปลงค่าปรับได้ผ่าน `POST /api/map`
  (เก็บใน `/livemap.json`) โดยไม่ต้องแฟลชเฟิร์มแวร์ใหม่
* Flash: Auto-Detect ขนาดไฟล์ 32/48/64/96/128/192/256/384 KB, ตรวจเทียบขนาดกับ ECU,
  Checksum อัตโนมัติ (SUM16 / SUM32 complement — เลือกจากไฟล์ `/backup_orig.bin` ถ้ามี)
* ก่อนแฟลชครั้งแรกระบบสำรองไฟล์เดิมไว้ที่ `/backup_orig.bin` อัตโนมัติ
* Recovery Mode: เขียน `/backup_orig.bin` กลับด้วยบล็อก 64 ไบต์ มี gap ระหว่างไบต์ 2 ms และ retry 6 ครั้ง
* เฟิร์มแวร์บล็อกแฟลชเมื่อแบตรถ ≤ 11.5 V หรือไม่มีข้อมูลสดจาก ECU
* หน้าเว็บ (UI) ล็อกปุ่มเขียนเมื่อแบต < 12.2 V (เข้มกว่าเฟิร์มแวร์โดยเจตนา)
* OTA: `POST /update` แบบ multipart — ฟิลด์ `firmware` = สเก็ตช์, ฟิลด์ `filesystem` = ภาพ LittleFS

### โปรโตคอลที่ต้องยืนยันกับ ECU รุ่นของคุณ

คำสั่งวินิจฉัยมาตรฐาน (init / Table / DTC) อยู่ใน `include/config.h` ส่วนคำสั่งอ่าน-เขียน Flash
(`0x7B` session, `0x7C` read block, `0x7D` write block) เป็น **MotorBoy block protocol** ที่ต้องตรงกับ
Kernel/Bootloader ที่รันอยู่บน ECU เป้าหมาย และ offset/สเกลของข้อมูลสด (`include/livemap.h`) เป็นค่าเริ่มต้น
ควรเทียบกับ ECU จริงบนโต๊ะทดสอบก่อนใช้งานกับรถลูกค้า ทุกค่าเปลี่ยนได้ที่ไฟล์ config เดียว

### โหมด demo (`nodemcuv2_demo`)

- `-D MB_DEMO=1`: ค่าสดเป็นค่าจำลอง, ถือว่าเชื่อมกับ ECU แล้ว, รหัสตั้งค่า `DEMO2026` (ไม่ใช้ `setup.json`)
- Flash / DTC / Dump ตอบ `501` พร้อมข้อความว่าเป็นโหมดจำลอง
- `pio run -e nodemcuv2_demo -t upload` แล้ว `-t uploadfs`
- เวอร์ชันใช้สำหรับ OTA ทดสอบ: แก้ `MOTORBOY_VERSION` ทุกครั้งที่เปลี่ยน firmware (สคริปต์ `tools/publish_demo.py` จะไม่ publish ถ้าไบนารีเปลี่ยนแต่เวอร์ชันเดิม)
- CI job `demo-firmware` build แล้ว commit ไปที่ `firmware/demo/`

### OTA

- แอปอ่าน `MB_OTA_URL` (ใน `gradle.properties`) → `manifest.json` → ดาวน์โหลดไฟล์และตรวจ SHA-256
- แอปข้ามการดาวน์โหลดถ้า `version` ไม่เปลี่ยน
- ยังไม่มี signature และ variant guard (ดู `CODE_REVIEW.md` N1, N3)

## 3) Android App

```bash
cd Android_App_Kotlin
gradle wrapper --gradle-version 8.7     # ครั้งแรกเท่านั้น (สร้าง gradlew)
./gradlew assembleRelease
# APK: app/build/outputs/apk/release/app-release.apk
```

* Android 8–9: `WifiConfiguration` + `BroadcastReceiver` · Android 10+: `WifiNetworkSpecifier` + `bindProcessToNetwork`
* ผู้ใช้กรอกรหัสตั้งค่าที่พิมพ์บนกล่องเพียงครั้งเดียว หลังจากนั้นเชื่อมอัตโนมัติ (รหัสผ่าน/Token เก็บในเครื่อง ไม่ฝังใน APK)
* WebView ฉีด `X-MotorBoy-App` ให้ทุก GET ผ่าน `shouldInterceptRequest` และหน้าเว็บแนบ Header เองสำหรับ POST;
  โดเมนอื่นถูกบล็อกทั้งหมด
* Dual-OTA: เมื่อมีเน็ต แอปโหลด `manifest.json` + ไฟล์ `.bin` (ตรวจ SHA-256) เก็บในเครื่อง แล้วยิงเข้า `/update`
  เมื่อเชื่อมกล่อง (ออฟไลน์) — ตั้งค่า `MB_OTA_URL` ใน `gradle.properties`

## 4) เว็บ UI (ui_v2)

- ต้นฉบับ: `ui_v2/index.html` — ไฟล์เดียว ไม่มี dependency ภายนอก ทำงานออฟไลน์
- `data/index.html` คือสำเนาที่อยู่ในภาพ LittleFS (CI ตรวจว่าเหมือนกันทุกไบต์ด้วย `cmp`)
- แท็บ: TELEMETRY (ค่าสด), HEALTH (สแกนเซ็นเซอร์ 10 วินาที), DTC, FLASHER (สำรอง/เขียน/Recovery)
- รายละเอียดการใช้งานดูที่ `docs/USER_MANUAL.md`

## ข้อควรระวัง

การแฟลช ECU มีความเสี่ยงทำให้กล่องเสียหาย ใช้เฉพาะกับกล่องและรถที่คุณมีสิทธิ์ดัดแปลงตามกฎหมายท้องถิ่น
ต่อแบตเตอรี่/เครื่องชาร์จคงที่ทุกครั้ง และทดสอบบนกล่องสำรองก่อนเสมอ
''',
    'Android_App_Kotlin/.gitignore': r'''.gradle/
build/
local.properties
.idea/
*.iml
''',
    'Android_App_Kotlin/build.gradle.kts': r'''plugins {
    id("com.android.application") version "8.5.2" apply false
    id("org.jetbrains.kotlin.android") version "1.9.24" apply false
}
''',
    'Android_App_Kotlin/gradle.properties': r'''# Committed build settings (no secrets here).
# Per-device secrets are NOT built in: the app receives them during first-time setup.
org.gradle.jvmargs=-Xmx2048m -Dfile.encoding=UTF-8
android.useAndroidX=true
kotlin.code.style=official
android.nonTransitiveRClass=true
# OTA manifest for the demo firmware (published by CI into firmware/demo/). Test phase: this branch. Switch to main after the merge.
MB_OTA_URL=https://raw.githubusercontent.com/sirisakboy/esp-tools-ecu/arena/b9b5cd12-esp-tools-ecu/firmware/demo/manifest.json
''',
    'Android_App_Kotlin/gradlew': r'''#!/bin/sh

#
# Copyright © 2015-2021 the original authors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

##############################################################################
#
#   Gradle start up script for POSIX generated by Gradle.
#
#   Important for running:
#
#   (1) You need a POSIX-compliant shell to run this script. If your /bin/sh is
#       noncompliant, but you have some other compliant shell such as ksh or
#       bash, then to run this script, type that shell name before the whole
#       command line, like:
#
#           ksh Gradle
#
#       Busybox and similar reduced shells will NOT work, because this script
#       requires all of these POSIX shell features:
#         * functions;
#         * expansions «$var», «${var}», «${var:-default}», «${var+SET}»,
#           «${var#prefix}», «${var%suffix}», and «$( cmd )»;
#         * compound commands having a testable exit status, especially «case»;
#         * various built-in commands including «command», «set», and «ulimit».
#
#   Important for patching:
#
#   (2) This script targets any POSIX shell, so it avoids extensions provided
#       by Bash, Ksh, etc; in particular arrays are avoided.
#
#       The "traditional" practice of packing multiple parameters into a
#       space-separated string is a well documented source of bugs and security
#       problems, so this is (mostly) avoided, by progressively accumulating
#       options in "$@", and eventually passing that to Java.
#
#       Where the inherited environment variables (DEFAULT_JVM_OPTS, JAVA_OPTS,
#       and GRADLE_OPTS) rely on word-splitting, this is performed explicitly;
#       see the in-line comments for details.
#
#       There are tweaks for specific operating systems such as AIX, CygWin,
#       Darwin, MinGW, and NonStop.
#
#   (3) This script is generated from the Groovy template
#       https://github.com/gradle/gradle/blob/HEAD/subprojects/plugins/src/main/resources/org/gradle/api/internal/plugins/unixStartScript.txt
#       within the Gradle project.
#
#       You can find Gradle at https://github.com/gradle/gradle/.
#
##############################################################################

# Attempt to set APP_HOME

# Resolve links: $0 may be a link
app_path=$0

# Need this for daisy-chained symlinks.
while
    APP_HOME=${app_path%"${app_path##*/}"}  # leaves a trailing /; empty if no leading path
    [ -h "$app_path" ]
do
    ls=$( ls -ld "$app_path" )
    link=${ls#*' -> '}
    case $link in             #(
      /*)   app_path=$link ;; #(
      *)    app_path=$APP_HOME$link ;;
    esac
done

# This is normally unused
# shellcheck disable=SC2034
APP_BASE_NAME=${0##*/}
# Discard cd standard output in case $CDPATH is set (https://github.com/gradle/gradle/issues/25036)
APP_HOME=$( cd "${APP_HOME:-./}" > /dev/null && pwd -P ) || exit

# Use the maximum available, or set MAX_FD != -1 to use that value.
MAX_FD=maximum

warn () {
    echo "$*"
} >&2

die () {
    echo
    echo "$*"
    echo
    exit 1
} >&2

# OS specific support (must be 'true' or 'false').
cygwin=false
msys=false
darwin=false
nonstop=false
case "$( uname )" in                #(
  CYGWIN* )         cygwin=true  ;; #(
  Darwin* )         darwin=true  ;; #(
  MSYS* | MINGW* )  msys=true    ;; #(
  NONSTOP* )        nonstop=true ;;
esac

CLASSPATH=$APP_HOME/gradle/wrapper/gradle-wrapper.jar


# Determine the Java command to use to start the JVM.
if [ -n "$JAVA_HOME" ] ; then
    if [ -x "$JAVA_HOME/jre/sh/java" ] ; then
        # IBM's JDK on AIX uses strange locations for the executables
        JAVACMD=$JAVA_HOME/jre/sh/java
    else
        JAVACMD=$JAVA_HOME/bin/java
    fi
    if [ ! -x "$JAVACMD" ] ; then
        die "ERROR: JAVA_HOME is set to an invalid directory: $JAVA_HOME

Please set the JAVA_HOME variable in your environment to match the
location of your Java installation."
    fi
else
    JAVACMD=java
    if ! command -v java >/dev/null 2>&1
    then
        die "ERROR: JAVA_HOME is not set and no 'java' command could be found in your PATH.

Please set the JAVA_HOME variable in your environment to match the
location of your Java installation."
    fi
fi

# Increase the maximum file descriptors if we can.
if ! "$cygwin" && ! "$darwin" && ! "$nonstop" ; then
    case $MAX_FD in #(
      max*)
        # In POSIX sh, ulimit -H is undefined. That's why the result is checked to see if it worked.
        # shellcheck disable=SC2039,SC3045
        MAX_FD=$( ulimit -H -n ) ||
            warn "Could not query maximum file descriptor limit"
    esac
    case $MAX_FD in  #(
      '' | soft) :;; #(
      *)
        # In POSIX sh, ulimit -n is undefined. That's why the result is checked to see if it worked.
        # shellcheck disable=SC2039,SC3045
        ulimit -n "$MAX_FD" ||
            warn "Could not set maximum file descriptor limit to $MAX_FD"
    esac
fi

# Collect all arguments for the java command, stacking in reverse order:
#   * args from the command line
#   * the main class name
#   * -classpath
#   * -D...appname settings
#   * --module-path (only if needed)
#   * DEFAULT_JVM_OPTS, JAVA_OPTS, and GRADLE_OPTS environment variables.

# For Cygwin or MSYS, switch paths to Windows format before running java
if "$cygwin" || "$msys" ; then
    APP_HOME=$( cygpath --path --mixed "$APP_HOME" )
    CLASSPATH=$( cygpath --path --mixed "$CLASSPATH" )

    JAVACMD=$( cygpath --unix "$JAVACMD" )

    # Now convert the arguments - kludge to limit ourselves to /bin/sh
    for arg do
        if
            case $arg in                                #(
              -*)   false ;;                            # don't mess with options #(
              /?*)  t=${arg#/} t=/${t%%/*}              # looks like a POSIX filepath
                    [ -e "$t" ] ;;                      #(
              *)    false ;;
            esac
        then
            arg=$( cygpath --path --ignore --mixed "$arg" )
        fi
        # Roll the args list around exactly as many times as the number of
        # args, so each arg winds up back in the position where it started, but
        # possibly modified.
        #
        # NB: a `for` loop captures its iteration list before it begins, so
        # changing the positional parameters here affects neither the number of
        # iterations, nor the values presented in `arg`.
        shift                   # remove old arg
        set -- "$@" "$arg"      # push replacement arg
    done
fi


# Add default JVM options here. You can also use JAVA_OPTS and GRADLE_OPTS to pass JVM options to this script.
DEFAULT_JVM_OPTS='-Dfile.encoding=UTF-8 "-Xmx64m" "-Xms64m"'

# Collect all arguments for the java command:
#   * DEFAULT_JVM_OPTS, JAVA_OPTS, JAVA_OPTS, and optsEnvironmentVar are not allowed to contain shell fragments,
#     and any embedded shellness will be escaped.
#   * For example: A user cannot expect ${Hostname} to be expanded, as it is an environment variable and will be
#     treated as '${Hostname}' itself on the command line.

set -- \
        "-Dorg.gradle.appname=$APP_BASE_NAME" \
        -classpath "$CLASSPATH" \
        org.gradle.wrapper.GradleWrapperMain \
        "$@"

# Stop when "xargs" is not available.
if ! command -v xargs >/dev/null 2>&1
then
    die "xargs is not available"
fi

# Use "xargs" to parse quoted args.
#
# With -n1 it outputs one arg per line, with the quotes and backslashes removed.
#
# In Bash we could simply go:
#
#   readarray ARGS < <( xargs -n1 <<<"$var" ) &&
#   set -- "${ARGS[@]}" "$@"
#
# but POSIX shell has neither arrays nor command substitution, so instead we
# post-process each arg (as a line of input to sed) to backslash-escape any
# character that might be a shell metacharacter, then use eval to reverse
# that process (while maintaining the separation between arguments), and wrap
# the whole thing up as a single "set" statement.
#
# This will of course break if any of these variables contains a newline or
# an unmatched quote.
#

eval "set -- $(
        printf '%s\n' "$DEFAULT_JVM_OPTS $JAVA_OPTS $GRADLE_OPTS" |
        xargs -n1 |
        sed ' s~[^-[:alnum:]+,./:=@_]~\\&~g; ' |
        tr '\n' ' '
    )" '"$@"'

exec "$JAVACMD" "$@"
''',
    'Android_App_Kotlin/settings.gradle.kts': r'''pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = "MotorBoyECU"
include(":app")
''',
    'Android_App_Kotlin/app/build.gradle.kts': r'''plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

fun prop(name: String, default: String = ""): String = (project.findProperty(name) as String?) ?: default

android {
    namespace = "com.motorboy.ecu"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.motorboy.ecu"
        minSdk = 26
        targetSdk = 34
        versionCode = 41
        versionName = "@@VERSION@@"

        buildConfigField("String", "MB_OTA_URL", "\"${prop("MB_OTA_URL")}\"")
    }

    buildFeatures {
        buildConfig = true
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            // Signed with the debug key so `assembleRelease` yields an installable APK.
            // Replace with your own keystore for Play Store distribution.
            signingConfig = signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
}
''',
    'Android_App_Kotlin/app/src/main/AndroidManifest.xml': r'''<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    xmlns:tools="http://schemas.android.com/tools">

    <uses-permission android:name="android.permission.INTERNET" />
    <uses-permission android:name="android.permission.ACCESS_NETWORK_STATE" />
    <uses-permission android:name="android.permission.CHANGE_NETWORK_STATE" />
    <uses-permission android:name="android.permission.ACCESS_WIFI_STATE" />
    <uses-permission android:name="android.permission.CHANGE_WIFI_STATE" />
    <uses-permission android:name="android.permission.ACCESS_FINE_LOCATION" />
    <uses-permission
        android:name="android.permission.NEARBY_WIFI_DEVICES"
        android:usesPermissionFlags="neverForLocation"
        tools:targetApi="33" />
    <uses-permission android:name="android.permission.VIBRATE" />

    <uses-feature android:name="android.hardware.wifi" android:required="true" />

    <application
        android:allowBackup="false"
        android:icon="@mipmap/ic_launcher"
        android:label="@string/app_name"
        android:networkSecurityConfig="@xml/network_security_config"
        android:supportsRtl="false"
        android:theme="@style/Theme.MotorBoy"
        android:usesCleartextTraffic="false">

        <activity
            android:name=".MainActivity"
            android:configChanges="orientation|screenSize|keyboardHidden|smallestScreenSize|screenLayout"
            android:exported="true"
            android:windowSoftInputMode="adjustResize">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>
    </application>
</manifest>
''',
    'Android_App_Kotlin/app/src/main/assets/ecu_profiles.json': r'''{
  "schema": 1,
  "note": "ฐานข้อมูลโปรไฟล์ ECU หลักของโปรเจกต์ แก้ไขที่นี่เท่านั้น แอป Android จะคัดลอกไฟล์นี้ตอน build (gen/embed.py). ค่าที่ยังไม่รู้ให้เป็น null",
  "fields": {
    "id": "รหัสภายในที่ไม่ซ้ำ เช่น HND-0001",
    "ecmId": "ECM ID แบบ hex ตัวพิมพ์ใหญ่ ตรงกับ link.id ที่กล่องส่งมา",
    "ecuCode": "รหัสกล่อง ECU (part number) หรือ null",
    "model": "ชื่อรุ่นรถที่แอปแสดง เช่น Honda Civic",
    "year": "ปีที่ผลิต เช่น 2001-2003",
    "sizeBytes": "ขนาดไฟล์ flash เป็นไบต์ หรือ null",
    "checksumOffset": "ตำแหน่ง checksum (ไบต์) หรือ null ถ้ายังไม่ยืนยัน",
    "checksumAlgo": "ชื่ออัลกอริทึม checksum หรือ null",
    "status": "seed (ยังไม่ยืนยัน) | verified (ยืนยันกับไฟล์จริงแล้ว)",
    "source": "ที่มาของข้อมูล เช่น ชื่อเอกสาร หรือ learned-app"
  },
  "profiles": []
}
''',
    'Android_App_Kotlin/app/src/main/java/com/motorboy/ecu/CredentialStore.kt': r'''package com.motorboy.ecu

import android.content.Context

/** App token issued by the box during first-time setup. The Wi-Fi password stays on the box. */
data class Credentials(val token: String)

/**
 * Stores the token in this app's private preferences (not in the APK, not in the repo).
 * android:allowBackup="false" in the manifest keeps the token out of cloud backups.
 */
object CredentialStore {
    private const val PREFS = "motorboy_device"

    fun load(ctx: Context): Credentials? {
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val token = p.getString("token", null) ?: return null
        if (token.length < 32) return null
        return Credentials(token)
    }

    /** Forgets the token so the setup screen opens again (e.g. after a factory reset). */
    fun clear(ctx: Context) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().remove("token").commit()
    }

    fun save(ctx: Context, c: Credentials) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("token", c.token)
            .commit()
    }
}
''',
    'Android_App_Kotlin/app/src/main/java/com/motorboy/ecu/Discovery.kt': r'''package com.motorboy.ecu

import android.net.Network
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.SocketTimeoutException
import org.json.JSONObject

/**
 * Finds the box on the home Wi-Fi by UDP broadcast (port 47808).
 * Sends "MOTORBOY?"; the box answers "MOTORBOY {json}". No secret is sent or received.
 */
object Discovery {
    const val PORT = 47808

    class Found(val ip: String, val provisioned: Boolean)

    /**
     * First box that answers within [timeoutMs], or null. Blocking: call off the UI thread.
     * With [network] (the home Wi-Fi) the broadcast goes out there even when mobile data is on;
     * if that bind fails it falls back to the default network.
     */
    fun find(timeoutMs: Int = 3000, network: Network? = null): Found? {
        val msg = "MOTORBOY?".toByteArray(Charsets.UTF_8)
        val bcast = InetAddress.getByName("255.255.255.255")
        val buf = ByteArray(512)
        DatagramSocket().use { s ->
            network?.let { n -> runCatching { n.bindSocket(s) } }
            s.broadcast = true
            s.soTimeout = 400
            val deadline = System.currentTimeMillis() + timeoutMs
            var lastSend = 0L
            while (System.currentTimeMillis() < deadline) {
                val now = System.currentTimeMillis()
                if (now - lastSend >= 500) {
                    s.send(DatagramPacket(msg, msg.size, bcast, PORT))
                    lastSend = now
                }
                try {
                    val p = DatagramPacket(buf, buf.size)
                    s.receive(p)
                    val text = String(p.data, 0, p.length, Charsets.UTF_8)
                    if (!text.startsWith("MOTORBOY ")) continue
                    val j = JSONObject(text.substring(9))
                    if (j.optString("name") != "MotorBoy") continue
                    val ip = p.address.hostAddress ?: continue
                    return Found(ip, j.optBoolean("provisioned", false))
                } catch (e: SocketTimeoutException) {
                    // no answer yet; the loop resends
                } catch (e: Exception) {
                    // malformed packet from another device; ignore
                }
            }
        }
        return null
    }
}
''',
    'Android_App_Kotlin/app/src/main/java/com/motorboy/ecu/Ecu.kt': r'''package com.motorboy.ecu

import android.net.Network
import java.net.HttpURLConnection
import java.net.URL

/**
 * Shared access point to the box.
 * [host] is the setup AP address while the box is in first-time setup; after setup it is the
 * box's IP on the home Wi-Fi, found by [Discovery].
 */
object Ecu {
    const val SETUP_HOST = "192.168.4.1"
    const val HEADER = "X-MotorBoy-App"

    @Volatile
    var host: String = SETUP_HOST

    val base: String get() = "http://$host"

    /** Network to bind requests to (only during setup on the MB-SETUP AP); null = normal network. */
    @Volatile
    var network: Network? = null

    /** Per-device app token, loaded from [CredentialStore] (never compiled into the APK). */
    @Volatile
    var token: String = ""

    fun isEcuHost(h: String?): Boolean = h != null && h == host

    /** Opens a connection to the box with the app secret header attached. */
    fun open(path: String, connectTimeout: Int = 6000, readTimeout: Int = 20000): HttpURLConnection {
        val url = URL(base + path)
        val conn = (network?.openConnection(url) ?: url.openConnection()) as HttpURLConnection
        conn.setRequestProperty(HEADER, token)
        conn.connectTimeout = connectTimeout
        conn.readTimeout = readTimeout
        return conn
    }
}
''',
    'Android_App_Kotlin/app/src/main/java/com/motorboy/ecu/EcuProfiles.kt': r'''package com.motorboy.ecu

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * ECU profile store.
 *
 * Two sources:
 *  - seed:    assets/ecu_profiles.json (shipped with the app, verified rows only)
 *  - learned: filesDir/ecu_profiles_learned.json (written automatically on every real connection)
 *
 * Matching uses the ECM ID the box reads (status link.id) and the image size:
 *  - "size": same ECM ID and same file size  (strongest)
 *  - "ecm":  same ECM ID only
 *  - "none": nothing known yet
 *
 * checksumOffset / checksumAlgo are stored for the future auto checksum fix. Nothing writes to the ECU from here.
 * Every connection is recorded (seen counter, lastSeen), so the data is kept even before the user names the car.
 */
object EcuProfiles {
    private const val LEARNED = "ecu_profiles_learned.json"

    private fun norm(s: String) = s.trim().uppercase()

    private fun readSeed(ctx: Context): JSONArray =
        runCatching {
            ctx.assets.open("ecu_profiles.json").bufferedReader().use { JSONObject(it.readText()).optJSONArray("profiles") }
        }.getOrNull() ?: JSONArray()

    private fun learnedFile(ctx: Context) = File(ctx.filesDir, LEARNED)

    private fun readLearned(ctx: Context): JSONObject {
        val f = learnedFile(ctx)
        val root = if (f.exists()) runCatching { JSONObject(f.readText()) }.getOrNull() else null
        return root ?: JSONObject().put("schema", 1).put("profiles", JSONArray())
    }

    private fun all(ctx: Context): List<JSONObject> {
        val out = mutableListOf<JSONObject>()
        val seed = readSeed(ctx)
        for (i in 0 until seed.length()) seed.optJSONObject(i)?.let { out.add(it) }
        val learned = readLearned(ctx).optJSONArray("profiles") ?: JSONArray()
        for (i in 0 until learned.length()) learned.optJSONObject(i)?.let { out.add(it) }
        return out
    }

    /** Best match for this ECU. sizeBytes = 0 when no image is available yet. */
    fun match(ctx: Context, ecmId: String, sizeBytes: Long): JSONObject {
        val id = norm(ecmId)
        val res = JSONObject().put("confidence", "none").put("profile", JSONObject.NULL).put("candidates", 0)
        if (id.isEmpty()) return res
        val same = all(ctx).filter { norm(it.optString("ecmId")) == id }
        res.put("candidates", same.size)
        if (same.isEmpty()) return res
        val sized = if (sizeBytes > 0) same.firstOrNull { it.optLong("sizeBytes", 0) == sizeBytes } else null
        return if (sized != null) res.put("confidence", "size").put("profile", sized)
        else res.put("confidence", "ecm").put("profile", same.first())
    }

    /**
     * Record one connection. Upserts by ECM ID + size: a seen-counter goes up and any non-empty
     * model / year / ecuCode the user typed replaces the old value. Returns the stored row.
     */
    @Synchronized
    fun learn(ctx: Context, ecmId: String, sizeBytes: Long, model: String, year: String, ecuCode: String): JSONObject {
        val id = norm(ecmId)
        require(id.isNotEmpty()) { "ไม่มี ECM ID" }
        val root = readLearned(ctx)
        val arr = root.optJSONArray("profiles") ?: JSONArray()
        val now = System.currentTimeMillis()
        // Find the existing row (same ECM ID and size) or create one. Non-null from here on.
        var found: JSONObject? = null
        for (i in 0 until arr.length()) {
            val r = arr.optJSONObject(i) ?: continue
            if (norm(r.optString("ecmId")) == id && r.optLong("sizeBytes", 0L) == sizeBytes) {
                found = r
                break
            }
        }
        val row: JSONObject = found ?: newRow(id, sizeBytes, now).also { arr.put(it) }
        if (model.isNotBlank()) row.put("model", model.trim())
        if (year.isNotBlank()) row.put("year", year.trim())
        if (ecuCode.isNotBlank()) row.put("ecuCode", ecuCode.trim().uppercase())
        row.put("seen", row.optInt("seen", 0) + 1)
        row.put("lastSeen", now)
        root.put("profiles", arr)
        learnedFile(ctx).writeText(root.toString(2))
        return row
    }

    private fun newRow(id: String, sizeBytes: Long, now: Long): JSONObject =
        JSONObject()
            .put("ecmId", id)
            .put("sizeBytes", sizeBytes)
            .put("sizeKB", sizeBytes / 1024L)
            .put("model", "")
            .put("year", "")
            .put("ecuCode", "")
            .put("checksumOffset", JSONObject.NULL)
            .put("checksumAlgo", JSONObject.NULL)
            .put("source", "learned")
            .put("seen", 0)
            .put("firstSeen", now)

    // ------------------------------------------------------------ dump file names
    // Rule (profiles/README.md): <read0|read1>_<ECU code or NOECU>_<ECM ID>_<CS offset or NOCS>.bin
    // read0 = first read of an ECM ID (before repair), read1 = the read after it. One of each per ECM ID.

    private fun token(s: String) = s.trim().uppercase().replace(Regex("[^A-Z0-9-]"), "")

    private fun nextState(root: JSONObject, id: String): String {
        val done = root.optJSONObject("dumps")?.optJSONObject(id)
        return if (done?.optBoolean("read0", false) == true) "read1" else "read0"
    }

    /** Which read the next dump of this ECM ID will be. */
    fun dumpNext(ctx: Context, ecmId: String): String = nextState(readLearned(ctx), norm(ecmId))

    /** File name for the next dump of this ECM ID; remembers that the state was used. */
    @Synchronized
    fun dumpName(ctx: Context, ecmId: String, ecuCode: String, csOffset: String): String {
        val id = norm(ecmId)
        require(id.isNotEmpty()) { "ไม่มี ECM ID" }
        val root = readLearned(ctx)
        val state = nextState(root, id)
        val dumps = root.optJSONObject("dumps") ?: JSONObject().also { root.put("dumps", it) }
        val entry = dumps.optJSONObject(id) ?: JSONObject().also { dumps.put(id, it) }
        entry.put(state, true)
        learnedFile(ctx).writeText(root.toString(2))
        val ecu = token(ecuCode).ifEmpty { "NOECU" }
        val cs = csOffset.trim().toLongOrNull()?.let { "CS%04X".format(it) } ?: "NOCS"
        return "${state}_${ecu}_${id}_${cs}.bin"
    }

    /** Start a new car with the same ECM ID: the next dump becomes read0 again. */
    @Synchronized
    fun dumpReset(ctx: Context, ecmId: String) {
        val root = readLearned(ctx)
        root.optJSONObject("dumps")?.remove(norm(ecmId))
        learnedFile(ctx).writeText(root.toString(2))
    }

    /** Learned rows as text, for export to Downloads. */
    fun learnedText(ctx: Context): String = readLearned(ctx).toString(2)
}
''',
    'Android_App_Kotlin/app/src/main/java/com/motorboy/ecu/MainActivity.kt': r'''package com.motorboy.ecu

import android.Manifest
import android.annotation.SuppressLint
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.text.InputType
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.webkit.WebView
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import kotlin.concurrent.thread
import org.json.JSONObject

class MainActivity : AppCompatActivity() {

    private lateinit var web: WebView
    private lateinit var overlay: LinearLayout
    private lateinit var status: TextView
    private lateinit var spinner: ProgressBar
    private lateinit var retry: Button
    private lateinit var setupAgain: Button
    private var wifiCb: ConnectivityManager.NetworkCallback? = null

    private lateinit var ota: OtaManager
    private lateinit var setupView: ScrollView
    private lateinit var ssidInput: EditText
    private lateinit var wifiPassInput: EditText
    private lateinit var setupStatus: TextView
    private lateinit var codeInput: EditText
    private lateinit var setupBtn: Button
    private var setupBusy = false
    private var pageLoaded = false
    private var chooserCb: ValueCallback<Array<Uri>>? = null

    private val chooser = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        chooserCb?.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(r.resultCode, r.data))
        chooserCb = null
    }

    private val permissions = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { res ->
        if (res.values.all { it }) startWifi() else showFailure(getString(R.string.need_permission))
    }

    private val batteryRx = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) = pushBattery(i)
    }

    @SuppressLint("SetJavaScriptEnabled", "JavascriptInterface")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        val root = FrameLayout(this).apply { setBackgroundColor(Color.parseColor("#0A0A12")) }

        ota = OtaManager(this) { json -> emitJs("nativeEvent('ota', ${JSONObject.quote(json.toString())})") }

        web = WebView(this).apply {
            setBackgroundColor(Color.parseColor("#0A0A12"))
            overScrollMode = View.OVER_SCROLL_NEVER
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                allowFileAccess = false
                allowContentAccess = false
                cacheMode = WebSettings.LOAD_NO_CACHE
                setSupportZoom(false)
                mediaPlaybackRequiresUserGesture = true
            }
            addJavascriptInterface(NativeBridge(this@MainActivity, ota) { r -> runOnUiThread { r() } }, "MotorBoyNative")
            webViewClient = SecureWebViewClient { started ->
                if (!started) {
                    pageLoaded = true
                    pushBattery(registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)))
                }
            }
            webChromeClient = object : WebChromeClient() {
                override fun onShowFileChooser(
                    view: WebView, cb: ValueCallback<Array<Uri>>, params: FileChooserParams
                ): Boolean {
                    chooserCb?.onReceiveValue(null)
                    chooserCb = cb
                    return try {
                        chooser.launch(params.createIntent())
                        true
                    } catch (e: Exception) {
                        chooserCb = null
                        false
                    }
                }
            }
        }
        root.addView(web, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))

        // connection overlay
        status = TextView(this).apply {
            setTextColor(Color.parseColor("#ECEAF4")); textSize = 16f; gravity = Gravity.CENTER
            typeface = Typeface.DEFAULT_BOLD
        }
        spinner = ProgressBar(this).apply { isIndeterminate = true }
        retry = Button(this).apply {
            text = getString(R.string.retry); visibility = View.GONE
            setOnClickListener { begin() }
        }
        setupAgain = Button(this).apply {
            text = "ตั้งค่ากล่องใหม่"; visibility = View.GONE
            setOnClickListener {
                CredentialStore.clear(this@MainActivity)
                Ecu.token = ""
                Ecu.host = Ecu.SETUP_HOST
                showSetup()
            }
        }
        val brand = TextView(this).apply {
            text = "MOTORBOY"; setTextColor(Color.WHITE); textSize = 13f; letterSpacing = 0.14f
            setBackgroundColor(Color.parseColor("#FF0033")); setPadding(24, 8, 24, 8)
            typeface = Typeface.DEFAULT_BOLD
        }
        overlay = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.parseColor("#0A0A12"))
            setPadding(48, 48, 48, 48)
            addView(brand)
            addView(spinner, LinearLayout.LayoutParams(160, 160).apply { topMargin = 48; bottomMargin = 32 })
            addView(status)
            addView(retry, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, 144).apply { topMargin = 32 })
            addView(setupAgain, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, 120).apply { topMargin = 16 })
        }
        root.addView(overlay, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))

        // first-time setup panel (shown only while the device has no credentials yet)
        setupStatus = TextView(this).apply {
            setTextColor(Color.parseColor("#ECEAF4")); textSize = 15f; gravity = Gravity.CENTER
        }
        codeInput = EditText(this).apply {
            hint = "รหัสบนกล่อง เช่น ABCD-EFGH"
            setHintTextColor(Color.GRAY); setTextColor(Color.WHITE)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS
            gravity = Gravity.CENTER; textSize = 20f
        }
        ssidInput = EditText(this).apply {
            hint = "ชื่อ Wi-Fi บ้าน (SSID)"
            setHintTextColor(Color.GRAY); setTextColor(Color.WHITE); textSize = 18f
        }
        wifiPassInput = EditText(this).apply {
            hint = "รหัส Wi-Fi บ้าน (8 ตัวขึ้นไป)"
            setHintTextColor(Color.GRAY); setTextColor(Color.WHITE); textSize = 18f
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        setupBtn = Button(this).apply {
            text = "ตั้งค่ากล่อง"
            setOnClickListener { runSetup() }
        }
        val setupPanel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.parseColor("#0A0A12"))
            setPadding(48, 48, 48, 48)
            addView(TextView(this@MainActivity).apply {
                text = "MOTORBOY"; setTextColor(Color.WHITE); textSize = 13f; letterSpacing = 0.14f
                setBackgroundColor(Color.parseColor("#FF0033")); setPadding(24, 8, 24, 8)
                typeface = Typeface.DEFAULT_BOLD
            })
            addView(setupStatus, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 32 })
            addView(codeInput, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 24 })
            addView(ssidInput, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 16 })
            addView(wifiPassInput, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 8 })
            addView(setupBtn, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, 144).apply { topMargin = 24 })
        }
        setupView = ScrollView(this).apply {
            setBackgroundColor(Color.parseColor("#0A0A12"))
            visibility = View.GONE
            addView(setupPanel)
        }
        root.addView(setupView, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        setContentView(root)

        ContextCompat.registerReceiver(this, batteryRx, IntentFilter(Intent.ACTION_BATTERY_CHANGED), ContextCompat.RECEIVER_NOT_EXPORTED)

        onBackPressedDispatcher.addCallback(this, object : androidx.activity.OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (web.canGoBack()) web.goBack() else finish()
            }
        })
        begin()
    }

    // ------------------------------------------------------------------ flow
    private fun begin() {
        retry.visibility = View.GONE
        spinner.visibility = View.VISIBLE
        overlay.visibility = View.VISIBLE
        status.text = getString(R.string.connecting)

        val need = mutableListOf<String>()
        if (Build.VERSION.SDK_INT >= 33) need += Manifest.permission.NEARBY_WIFI_DEVICES
        else need += Manifest.permission.ACCESS_FINE_LOCATION
        val missing = need.filter { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isEmpty()) startWifi() else permissions.launch(missing.toTypedArray())
    }

    /** Router mode: the box is on the home Wi-Fi, so the normal network is used (no binding). */
    private fun startWifi() {
        val c = CredentialStore.load(this)
        if (c == null) {
            showSetup()
            return
        }
        Ecu.token = c.token
        watchWifi()
        findBox()
    }

    /**
     * Keeps [Ecu.network] on the home Wi-Fi, so the box is reached over Wi-Fi even when mobile
     * data is on (Android 8.1 may otherwise send LAN traffic over 4G). The MB-SETUP AP
     * (192.168.4.x) is ignored here; setup binds it separately.
     */
    private fun watchWifi() {
        if (wifiCb != null) return
        val cm = getSystemService(ConnectivityManager::class.java) ?: return
        val req = NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build()
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(n: Network) {
                val addrs = cm.getLinkProperties(n)?.linkAddresses ?: emptyList()
                if (addrs.any { it.address.hostAddress?.startsWith("192.168.4.") == true }) return
                Ecu.network = n
                runOnUiThread {
                    if (Ecu.token.isNotEmpty() && !setupBusy && setupView.visibility != View.VISIBLE) refreshHost()
                }
            }
            override fun onLost(n: Network) {
                if (Ecu.network == n) Ecu.network = null
            }
        }
        runCatching { cm.registerNetworkCallback(req, cb) }
        wifiCb = cb
    }

    private fun stopWatchWifi() {
        val cb = wifiCb ?: return
        wifiCb = null
        getSystemService(ConnectivityManager::class.java)?.let { runCatching { it.unregisterNetworkCallback(cb) } }
        Ecu.network = null
    }

    /** Silent re-check after the Wi-Fi comes back. Reloads the page only if the box IP changed. */
    private fun refreshHost() {
        thread(name = "mb-rediscover") {
            val found = runCatching { Discovery.find(3000, Ecu.network) }.getOrNull()
            if (found != null && found.provisioned && found.ip != Ecu.host) {
                runOnUiThread {
                    Ecu.host = found.ip
                    onConnected()
                }
            }
        }
    }

    /**
     * Looks for the box on the home LAN (UDP discovery). Retries until [untilMs], so the user
     * has time to switch the phone back to the home Wi-Fi after setup.
     */
    private fun findBox(untilMs: Long = System.currentTimeMillis() + 30_000L) {
        overlay.visibility = View.VISIBLE
        spinner.visibility = View.VISIBLE
        retry.visibility = View.GONE
        setupAgain.visibility = View.GONE
        status.text = getString(R.string.connecting)
        thread(name = "mb-discover") {
            val found = runCatching { Discovery.find(3000, Ecu.network) }.getOrNull()
            runOnUiThread {
                when {
                    found != null && !found.provisioned -> showSetup()
                    found != null -> {
                        Ecu.host = found.ip
                        onConnected()
                    }
                    System.currentTimeMillis() < untilMs -> findBox(untilMs)
                    else -> showFailure(getString(R.string.failed) +
                        "\nไม่พบกล่องในเครือข่าย Wi-Fi นี้\nตรวจว่ามือถือเชื่อม Wi-Fi บ้านเดียวกับกล่องและกล่องเปิดอยู่\n" +
                        "ถ้าเปลี่ยนรหัส Wi-Fi บ้านหรือกล่องถูกรีเซ็ต ให้กด \"ตั้งค่ากล่องใหม่\"")
                }
            }
        }
    }

    private fun onConnected() {
        status.text = getString(R.string.connected)
        overlay.visibility = View.GONE
        // Always load from the current Ecu.host, so a new box IP after a DHCP change is used.
        web.loadUrl(Ecu.base + "/", mapOf(Ecu.HEADER to Ecu.token))
    }

    // ------------------------------------------------------------------ first-time setup
    private fun showSetup() {
        overlay.visibility = View.GONE
        setupView.visibility = View.VISIBLE
        setupBtn.isEnabled = true
        setupStatus.text = "ตั้งค่ากล่องครั้งแรก\n" +
            "1) เปิดข้อมูลมือถือ ปิดไว้ แล้วให้ Wi-Fi เชื่อม MB-SETUP\n" +
            "2) กรอกรหัสที่พิมพ์ไว้บนกล่อง ECU\n" +
            "3) กรอกชื่อและรหัส Wi-Fi บ้าน (กล่องจะไปเชื่อมเราเตอร์นี้)\n" +
            "4) กดตั้งค่า แล้วเปลี่ยนมือถือกลับไป Wi-Fi บ้าน\n\n" +
            "ถ้าเปลี่ยน Wi-Fi บ้าน: กดค้างปุ่ม FLASH บนกล่อง 5 วินาที กล่องจะกลับไปโหมด MB-SETUP ใช้รหัสเดิมบนกล่องได้\n\n" +
            "ถ้าเชื่อม MB-SETUP ไม่ได้อัตโนมัติ: เลือก MB-SETUP ในการตั้งค่า Wi-Fi ของมือถือ แล้วกลับมากดตั้งค่า"
    }

    private fun setupFailed(msg: String) {
        setupBusy = false
        setupBtn.isEnabled = true
        setupStatus.text = "ตั้งค่าไม่สำเร็จ: $msg"
    }

    /** Joins the open MB-SETUP AP, sends the one-time code and the home Wi-Fi name/password. */
    private fun runSetup() {
        if (setupBusy) return
        stopWatchWifi()  // setup binds the MB-SETUP AP itself
        val code = codeInput.text.toString().trim()
        val ssid = ssidInput.text.toString().trim()
        val wpass = wifiPassInput.text.toString()
        if (code.length < 6) { setupStatus.text = "รหัสสั้นเกินไป"; return }
        if (ssid.isEmpty() || ssid.length > 32) { setupStatus.text = "กรอกชื่อ Wi-Fi บ้านให้ถูกต้อง"; return }
        if (wpass.length < 8 || wpass.length > 63) { setupStatus.text = "รหัส Wi-Fi บ้านต้องมี 8-63 ตัวอักษร"; return }
        setupBusy = true
        setupBtn.isEnabled = false
        setupStatus.text = "กำลังเชื่อมต่อ MB-SETUP..."
        val setupNet = WifiConnector(this, "MB-SETUP", "", hidden = false)
        setupNet.connect { state, detail ->
            when (state) {
                WifiConnector.State.CONNECTING -> Unit
                WifiConnector.State.CONNECTED -> if (setupBusy) thread(name = "mb-setup") { postSetup(code, ssid, wpass, setupNet) }
                WifiConnector.State.LOST, WifiConnector.State.FAILED -> if (setupBusy) setupFailed("เชื่อมต่อ MB-SETUP ไม่ได้ ($detail)")
            }
        }
    }

    private fun postSetup(code: String, ssid: String, wpass: String, net: WifiConnector) {
        try {
            Ecu.host = Ecu.SETUP_HOST
            val c = Ecu.open("/api/setup", 6000, 15000)
            c.requestMethod = "POST"
            c.doOutput = true
            c.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            val body = JSONObject().put("code", code).put("wifiSsid", ssid).put("wifiPass", wpass)
            c.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            val http = c.responseCode
            val resp = (if (http in 200..299) c.inputStream else c.errorStream)
                ?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
            c.disconnect()
            val j = JSONObject(resp)
            if (http != 200 || !j.optBoolean("ok", false)) {
                runOnUiThread { net.disconnect(); setupFailed(j.optString("error", "HTTP $http")) }
                return
            }
            val token = j.getString("token")
            CredentialStore.save(this, Credentials(token))
            Ecu.token = token
            runOnUiThread {
                setupBusy = false
                net.disconnect()
                setupView.visibility = View.GONE
                codeInput.setText("")
                wifiPassInput.setText("")
                // The box restarts and joins the home router. The phone must go back to the home Wi-Fi.
                overlay.visibility = View.VISIBLE
                spinner.visibility = View.VISIBLE
                retry.visibility = View.GONE
                status.text = "ตั้งค่าเสร็จแล้ว กล่องกำลังเชื่อม Wi-Fi บ้าน\nเปลี่ยนมือถือกลับไป Wi-Fi บ้าน แล้วรอสักครู่"
                watchWifi()
                findBox(System.currentTimeMillis() + 90_000L)
            }
        } catch (e: Exception) {
            runOnUiThread { net.disconnect(); setupFailed(e.message ?: "ผิดพลาด") }
        }
    }

    private fun showFailure(msg: String) {
        overlay.visibility = View.VISIBLE
        spinner.visibility = View.GONE
        retry.visibility = View.VISIBLE
        setupAgain.visibility = View.VISIBLE
        status.text = msg
    }

    // ------------------------------------------------------------------ JS helpers
    private fun emitJs(call: String) {
        runOnUiThread {
            web.evaluateJavascript(
                "(function(){var g=window.MOTORBOY&&MOTORBOY.PROJECT&&MOTORBOY.PROJECT.GARAGE;if(g){g.$call;}})();", null
            )
        }
    }

    private fun pushBattery(i: Intent?) {
        if (i == null || !pageLoaded) return
        val level = i.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
        val scale = i.getIntExtra(BatteryManager.EXTRA_SCALE, 100)
        if (level < 0 || scale <= 0) return
        val pct = level * 100 / scale
        val status = i.getIntExtra(BatteryManager.EXTRA_STATUS, -1)
        val charging = status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL
        emitJs("setPhoneBattery($pct, $charging)")
    }

    override fun onDestroy() {
        runCatching { unregisterReceiver(batteryRx) }
        stopWatchWifi()
        web.destroy()
        super.onDestroy()
    }
}
''',
    'Android_App_Kotlin/app/src/main/java/com/motorboy/ecu/NativeBridge.kt': r'''package com.motorboy.ecu

import android.content.ContentValues
import android.content.Context
import android.os.Build
import android.os.Environment
import android.os.VibrationEffect
import android.os.Vibrator
import android.provider.MediaStore
import android.webkit.JavascriptInterface
import android.widget.Toast
import java.io.File
import java.io.OutputStream
import kotlin.concurrent.thread

/** JS <-> Kotlin bridge exposed to the ECU page as `window.MotorBoyNative`. */
class NativeBridge(
    private val ctx: Context,
    private val ota: OtaManager,
    private val runUi: (() -> Unit) -> Unit
) {
    private val vibrator: Vibrator? = ctx.getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator

    @JavascriptInterface
    fun token(): String = Ecu.token

    @JavascriptInterface
    fun appVersion(): String = BuildConfig.VERSION_NAME

    /** Pattern in ms, comma separated (vibrate, pause, vibrate...) - same layout as navigator.vibrate. */
    @JavascriptInterface
    fun vibrate(csv: String) {
        val v = vibrator ?: return
        if (!v.hasVibrator()) return
        val p = csv.split(',').mapNotNull { it.trim().toLongOrNull()?.coerceIn(0, 400) }
        if (p.isEmpty()) return
        v.vibrate(VibrationEffect.createWaveform(longArrayOf(0L) + p, -1))
    }

    @JavascriptInterface
    fun otaInfo(): String = ota.info().toString()

    @JavascriptInterface
    fun otaCheck() = ota.check()

    /** Download a specific release from the manifest (newer or older: downgrade / rollback). */
    @JavascriptInterface
    fun otaCheckVersion(version: String) = ota.check(version.trim())

    @JavascriptInterface
    fun otaPush() = ota.push()

    /** Best profile for an ECM ID + image size. Returns JSON {confidence, profile, candidates}. */
    @JavascriptInterface
    fun profileMatch(ecmId: String, sizeBytes: String): String = runCatching {
        EcuProfiles.match(ctx, ecmId, sizeBytes.toLongOrNull() ?: 0L).toString()
    }.getOrElse { "{\"confidence\":\"none\"}" }

    /** Record a connection (auto on each new ECM ID, and again when the user names the car). Returns the stored row. */
    @JavascriptInterface
    fun profileLearn(ecmId: String, sizeBytes: String, model: String, year: String, ecuCode: String): String = runCatching {
        EcuProfiles.learn(ctx, ecmId, sizeBytes.toLongOrNull() ?: 0L, model, year, ecuCode).toString()
    }.getOrElse { "{\"error\":\"${(it.message ?: "learn failed").replace("\"", "'")}\"}" }

    /** Which read the next dump will be: "read0" (before repair) or "read1" (after). */
    @JavascriptInterface
    fun dumpNext(ecmId: String): String = runCatching { EcuProfiles.dumpNext(ctx, ecmId) }.getOrElse { "read0" }

    /** File name for the next dump (rule in profiles/README.md). Empty string on error. */
    @JavascriptInterface
    fun dumpName(ecmId: String, ecuCode: String, csOffset: String): String =
        runCatching { EcuProfiles.dumpName(ctx, ecmId, ecuCode, csOffset) }.getOrElse { "" }

    /** Start a new car with this ECM ID (the next dump becomes read0). */
    @JavascriptInterface
    fun dumpReset(ecmId: String) {
        runCatching { EcuProfiles.dumpReset(ctx, ecmId) }
    }

    /** Save all learned profiles to Downloads/MotorBoy so they can be sent to the repository. */
    @JavascriptInterface
    fun profileExport(): String = runCatching {
        val stamp = java.text.SimpleDateFormat("yyyyMMdd_HHmmss", java.util.Locale.US).format(java.util.Date())
        val text = EcuProfiles.learnedText(ctx)
        val where = save("ecu_profiles_learned_$stamp.json") { it.write(text.toByteArray(Charsets.UTF_8)) }
        runUi { Toast.makeText(ctx, "ส่งออกแล้ว: $where", Toast.LENGTH_LONG).show() }
        where
    }.getOrElse { "error: ${it.message}" }

    /** Download a file from the ECU (with the secret header) into Downloads/MotorBoy. */
    @JavascriptInterface
    fun download(path: String, name: String) {
        if (!path.startsWith("/api/download?f=")) return
        val safe = name.replace(Regex("[^A-Za-z0-9._-]"), "_")
        thread(name = "mb-download") {
            try {
                val c = Ecu.open(path, 6000, 60_000)
                if (c.responseCode != 200) throw IllegalStateException("HTTP ${c.responseCode}")
                val fileName = if (safe.endsWith(".bin")) safe else "$safe.bin"  // name is set by the caller (dump naming rule)
                val where = save(fileName) { out -> c.inputStream.use { it.copyTo(out) } }
                c.disconnect()
                runUi { Toast.makeText(ctx, "บันทึกแล้ว: $where", Toast.LENGTH_LONG).show() }
            } catch (e: Exception) {
                runUi { Toast.makeText(ctx, "บันทึกไฟล์ไม่สำเร็จ: ${e.message}", Toast.LENGTH_LONG).show() }
            }
        }
    }

    private fun save(fileName: String, writer: (OutputStream) -> Unit): String {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, fileName)
                put(MediaStore.Downloads.MIME_TYPE, "application/octet-stream")
                put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/MotorBoy")
            }
            val uri = ctx.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw IllegalStateException("สร้างไฟล์ไม่ได้")
            ctx.contentResolver.openOutputStream(uri)!!.use(writer)
            return "Download/MotorBoy/$fileName"
        }
        val dir = ctx.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: ctx.filesDir
        val f = File(dir, fileName)
        f.outputStream().use(writer)
        return f.absolutePath
    }
}
''',
    'Android_App_Kotlin/app/src/main/java/com/motorboy/ecu/OtaManager.kt': r'''package com.motorboy.ecu

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import org.json.JSONObject
import java.io.File
import java.io.FileInputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Dual-OTA:
 *  1) check()  - while the phone has internet (4G/5G/other Wi-Fi) download the manifest + files
 *  2) push()   - later, while joined to the ECU Wi-Fi (no internet), upload them to ESP8266 /update
 *
 * Manifest JSON:
 * { "version": "4.1.1",
 *   "firmware":   { "url": "https://.../firmware.bin",   "sha256": "<hex>" },
 *   "filesystem": { "url": "https://.../littlefs.bin",   "sha256": "<hex>" },
 *   "releases": [ { "version": "4.1.1", "firmware": {...}, "filesystem": {...} }, ... ] }
 * Either section may be omitted. "releases" lists the newest few versions (the server keeps 5);
 * the user can install any of them, including an older one (downgrade / rollback).
 */
class OtaManager(
    private val ctx: Context,
    private val emit: (JSONObject) -> Unit
) {
    private val dir = File(ctx.filesDir, "ota").apply { mkdirs() }
    private val prefs = ctx.getSharedPreferences("motorboy_ota", Context.MODE_PRIVATE)
    private val cm = ctx.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
    private val pool = Executors.newSingleThreadExecutor()
    private val busy = AtomicBoolean(false)

    private val fwFile get() = File(dir, "firmware.bin")
    private val fsFile get() = File(dir, "filesystem.bin")

    /** Versions listed by the last successful manifest check (cached, works offline). */
    private fun cachedManifest(): JSONObject? =
        prefs.getString("manifest", null)?.let { runCatching { JSONObject(it) }.getOrNull() }

    fun info(): JSONObject {
        val installed = prefs.getString("version", "") ?: ""
        val mf = cachedManifest()
        val latest = mf?.optString("version", "") ?: ""
        val versions = org.json.JSONArray()
        mf?.optJSONArray("releases")?.let { arr ->
            for (i in 0 until arr.length()) arr.optJSONObject(i)?.optString("version")?.let { versions.put(it) }
        }
        return JSONObject()
            .put("enabled", BuildConfig.MB_OTA_URL.isNotBlank())
            .put("version", installed)
            .put("latest", latest)
            .put("updateAvailable", latest.isNotEmpty() && isNewer(latest, installed))
            .put("versions", versions)
            .put("fwReady", fwFile.exists())
            .put("fsReady", fsFile.exists())
            .put("busy", busy.get())
    }

    /** True when version a is newer than b. Compares the numbers in each string ("demo-0.1.6" > "demo-0.1.5"). */
    fun isNewer(a: String, b: String): Boolean {
        if (b.isEmpty()) return true
        val x = Regex("\\d+").findAll(a).map { it.value.toLong() }.toList()
        val y = Regex("\\d+").findAll(b).map { it.value.toLong() }.toList()
        for (i in 0 until maxOf(x.size, y.size)) {
            val d = (x.getOrElse(i) { 0L }) - (y.getOrElse(i) { 0L })
            if (d != 0L) return d > 0
        }
        return false
    }

    /** Top-level entry when wanted is null or the latest; otherwise the matching item in "releases". */
    private fun pickRelease(mf: JSONObject, wanted: String?): JSONObject {
        val top = mf.optString("version", "")
        if (wanted.isNullOrBlank() || wanted == top) return mf
        val arr = mf.optJSONArray("releases") ?: throw IllegalStateException("Manifest ไม่มีรายการเวอร์ชันเก่า")
        for (i in 0 until arr.length()) {
            val r = arr.optJSONObject(i) ?: continue
            if (r.optString("version") == wanted) return r
        }
        throw IllegalStateException("ไม่พบเวอร์ชัน $wanted ในเซิร์ฟเวอร์")
    }

    private fun ev(phase: String, pct: Int, msg: String) {
        emit(JSONObject().put("phase", phase).put("pct", pct).put("msg", msg))
    }

    // ------------------------------------------------------------------ download
    @Suppress("DEPRECATION")
    private fun internetNetwork(): Network? = cm.allNetworks.firstOrNull {
        val c = cm.getNetworkCapabilities(it)
        c != null && c.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
            c.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
    }

    /** wanted = null installs the latest; a version string installs that release (upgrade or downgrade). */
    fun check(wanted: String? = null) {
        if (BuildConfig.MB_OTA_URL.isBlank()) { ev("error", 0, "ยังไม่ได้ตั้งค่า URL อัปเดต"); return }
        if (!busy.compareAndSet(false, true)) return
        pool.execute {
            try {
                val net = internetNetwork() ?: throw IllegalStateException("ไม่มีอินเทอร์เน็ต (เปิด 4G/5G ก่อน)")
                ev("check", 2, "กำลังตรวจเวอร์ชัน")
                val text = httpText(net, BuildConfig.MB_OTA_URL)
                val root = JSONObject(text)
                prefs.edit().putString("manifest", text).apply()
                val mf = pickRelease(root, wanted)
                val version = mf.optString("version", "")
                val jobs = listOf(
                    Triple("filesystem", mf.optJSONObject("filesystem"), fsFile),
                    Triple("firmware", mf.optJSONObject("firmware"), fwFile)
                ).filter { it.second != null }
                if (jobs.isEmpty()) throw IllegalStateException("Manifest ไม่มีไฟล์อัปเดต")
                if (version.isNotEmpty() && version == prefs.getString("version", "") && jobs.all { it.third.exists() }) {
                    ev("done", 100, "ดาวน์โหลดไว้แล้ว เวอร์ชัน $version")
                    return@execute
                }
                jobs.forEachIndexed { i, (name, o, target) ->
                    val base = i * 100 / jobs.size
                    val span = 100 / jobs.size
                    download(net, o!!.getString("url"), o.optString("sha256", ""), target) { p ->
                        ev("download", base + p * span / 100, "ดาวน์โหลด $name $p%")
                    }
                }
                prefs.edit().putString("version", version).apply()
                ev("done", 100, "ดาวน์โหลดอัปเดตครบ เวอร์ชัน $version")
            } catch (e: Exception) {
                ev("error", 0, e.message ?: "ดาวน์โหลดล้มเหลว")
            } finally {
                busy.set(false)
            }
        }
    }

    private fun open(net: Network, url: String): HttpURLConnection {
        val u = URL(url)
        val c = net.openConnection(u) as HttpURLConnection
        c.connectTimeout = 10_000
        c.readTimeout = 30_000
        c.instanceFollowRedirects = true
        return c
    }

    private fun httpText(net: Network, url: String): String {
        val c = open(net, url)
        try {
            if (c.responseCode != 200) throw IllegalStateException("Manifest HTTP ${c.responseCode}")
            return c.inputStream.bufferedReader().use { it.readText() }
        } finally {
            c.disconnect()
        }
    }

    private fun download(net: Network, url: String, sha: String, target: File, progress: (Int) -> Unit) {
        val tmp = File(dir, target.name + ".part")
        val c = open(net, url)
        try {
            if (c.responseCode != 200) throw IllegalStateException("ดาวน์โหลดล้มเหลว HTTP ${c.responseCode}")
            val total = c.contentLengthLong
            val md = MessageDigest.getInstance("SHA-256")
            var got = 0L
            var lastP = -1
            c.inputStream.use { input ->
                tmp.outputStream().use { out ->
                    val buf = ByteArray(16 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        out.write(buf, 0, n)
                        md.update(buf, 0, n)
                        got += n
                        if (total > 0) {
                            val p = (got * 100 / total).toInt()
                            if (p != lastP) { lastP = p; progress(p) }
                        }
                    }
                }
            }
            val hex = md.digest().joinToString("") { "%02x".format(it) }
            if (sha.isNotBlank() && !hex.equals(sha.trim(), ignoreCase = true)) {
                tmp.delete()
                throw IllegalStateException("SHA-256 ไม่ตรง ไฟล์อาจเสียหาย")
            }
            if (got < 1024) { tmp.delete(); throw IllegalStateException("ไฟล์อัปเดตเล็กผิดปกติ") }
            target.delete()
            if (!tmp.renameTo(target)) throw IllegalStateException("บันทึกไฟล์ไม่สำเร็จ")
        } finally {
            c.disconnect()
        }
    }

    // ------------------------------------------------------------------ push to ESP8266
    fun push() {
        if (!busy.compareAndSet(false, true)) return
        pool.execute {
            try {
                val queue = listOf("filesystem" to fsFile, "firmware" to fwFile).filter { it.second.exists() }
                if (queue.isEmpty()) throw IllegalStateException("ไม่มีไฟล์อัปเดตที่ดาวน์โหลดไว้")
                queue.forEachIndexed { i, (field, file) ->
                    val base = i * 100 / queue.size
                    val span = 100 / queue.size
                    ev("push", base, "ส่ง $field ลงกล่อง")
                    upload(field, file) { p -> ev("push", base + p * span / 100, "ส่ง $field $p%") }
                    file.delete()
                    ev("push", base + span, "$field สำเร็จ รอกล่องรีสตาร์ท")
                    waitForEcu()
                }
                ev("done", 100, "อัปเดต OTA เสร็จ กล่องรีสตาร์ทแล้ว")
            } catch (e: Exception) {
                ev("error", 0, e.message ?: "OTA ล้มเหลว")
            } finally {
                busy.set(false)
            }
        }
    }

    private fun upload(field: String, file: File, progress: (Int) -> Unit) {
        val boundary = "----MotorBoy" + System.currentTimeMillis()
        val head = ("--$boundary\r\nContent-Disposition: form-data; name=\"$field\"; filename=\"${file.name}\"\r\n" +
            "Content-Type: application/octet-stream\r\n\r\n").toByteArray()
        val tail = "\r\n--$boundary--\r\n".toByteArray()
        val len = head.size + file.length() + tail.size
        val c = Ecu.open("/update", 8000, 120_000)
        try {
            c.requestMethod = "POST"
            c.doOutput = true
            c.setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
            c.setFixedLengthStreamingMode(len)
            c.outputStream.use { out ->
                out.write(head)
                FileInputStream(file).use { input ->
                    val buf = ByteArray(4096)
                    var sent = 0L
                    var lastP = -1
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        out.write(buf, 0, n)
                        sent += n
                        val p = (sent * 100 / file.length()).toInt()
                        if (p != lastP) { lastP = p; progress(p) }
                    }
                }
                out.write(tail)
            }
            val code = c.responseCode
            if (code != 200) {
                val err = (c.errorStream ?: c.inputStream).bufferedReader().use { it.readText() }
                val msg = runCatching { JSONObject(err).optString("error") }.getOrNull().orEmpty()
                throw IllegalStateException(if (msg.isNotBlank()) "OTA ถูกปฏิเสธ: $msg" else "OTA HTTP $code")
            }
        } finally {
            c.disconnect()
        }
    }

    private fun waitForEcu() {
        val until = System.currentTimeMillis() + 45_000
        Thread.sleep(3500)
        while (System.currentTimeMillis() < until) {
            try {
                val c = Ecu.open("/api/status", 2500, 2500)
                val ok = c.responseCode == 200
                c.disconnect()
                if (ok) return
            } catch (_: Exception) {
            }
            Thread.sleep(1200)
        }
        throw IllegalStateException("กล่องไม่กลับมาหลังรีสตาร์ท")
    }
}
''',
    'Android_App_Kotlin/app/src/main/java/com/motorboy/ecu/SecureWebViewClient.kt': r'''package com.motorboy.ecu

import android.graphics.Bitmap
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import java.io.ByteArrayInputStream

/**
 * App-exclusive WebView: every request to the ECU is re-issued with the secret
 * X-MotorBoy-App header through the bound Wi-Fi network. Any other host is blocked.
 */
class SecureWebViewClient(
    private val onPage: (started: Boolean) -> Unit
) : WebViewClient() {

    private fun reply(code: Int, reason: String, body: String) = WebResourceResponse(
        "text/plain", "utf-8", code, reason, mapOf("Cache-Control" to "no-store"),
        ByteArrayInputStream(body.toByteArray())
    )

    override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
        val uri = request.url
        if (!Ecu.isEcuHost(uri.host)) return reply(403, "Blocked", "blocked")
        // Non-GET requests (fetch POST/upload) are not interceptable; the page JS adds the header itself.
        if (!request.method.equals("GET", ignoreCase = true)) return null
        return try {
            val path = (uri.encodedPath ?: "/") + (uri.encodedQuery?.let { "?$it" } ?: "")
            val conn = Ecu.open(path)
            val code = conn.responseCode
            val stream = if (code >= 400) conn.errorStream else conn.inputStream
            val ct = conn.contentType ?: "application/octet-stream"
            val mime = ct.substringBefore(';').trim()
            val enc = Regex("charset=([^;]+)", RegexOption.IGNORE_CASE).find(ct)?.groupValues?.get(1)?.trim() ?: "utf-8"
            val reason = conn.responseMessage?.takeIf { it.isNotBlank() } ?: "OK"
            WebResourceResponse(
                mime, enc, code, reason, mapOf("Cache-Control" to "no-store"),
                stream ?: ByteArrayInputStream(ByteArray(0))
            )
        } catch (e: Exception) {
            reply(503, "Unavailable", "ECU unreachable")
        }
    }

    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
        !Ecu.isEcuHost(request.url.host)

    override fun onPageStarted(view: WebView, url: String?, favicon: Bitmap?) = onPage(true)
    override fun onPageFinished(view: WebView, url: String?) = onPage(false)
}
''',
    'Android_App_Kotlin/app/src/main/java/com/motorboy/ecu/WifiConnector.kt': r'''package com.motorboy.ecu

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.ConnectivityManager
import android.net.LinkProperties
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkInfo
import android.net.NetworkRequest
import android.net.wifi.WifiConfiguration
import android.net.wifi.WifiManager
import android.net.wifi.WifiNetworkSpecifier
import android.os.Build
import android.os.Handler
import android.os.Looper
import androidx.annotation.RequiresApi
import androidx.core.content.ContextCompat

/**
 * Dual-version automatic Wi-Fi join for the hidden MotorBoy SSID.
 *  - Android 8-9  (API 26-28): WifiConfiguration + BroadcastReceiver
 *  - Android 10+  (API 29+)  : WifiNetworkSpecifier + bindProcessToNetwork
 * The setup password is typed by the user during setup (MB-SETUP only); no stored password. An empty [pass] means an open
 * network, which is used only for the one-time setup AP ("MB-SETUP").
 */
class WifiConnector(
    context: Context,
    private val ssid: String,
    private val pass: String,
    private val hidden: Boolean = true
) {
    enum class State { CONNECTING, CONNECTED, LOST, FAILED }

    fun interface Listener {
        fun onState(state: State, detail: String)
    }

    private val ctx = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private val wifi = ctx.getSystemService(Context.WIFI_SERVICE) as WifiManager
    private val cm = ctx.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager

    private var specCallback: ConnectivityManager.NetworkCallback? = null
    private var receiver: BroadcastReceiver? = null
    private var timeout: Runnable? = null
    private var listener: Listener? = null

    fun connect(l: Listener) {
        disconnect()
        listener = l
        post(State.CONNECTING, ssid)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) connectModern() else connectLegacy()
    }

    fun disconnect() {
        timeout?.let { main.removeCallbacks(it) }
        timeout = null
        specCallback?.let { runCatching { cm.unregisterNetworkCallback(it) } }
        specCallback = null
        receiver?.let { runCatching { ctx.unregisterReceiver(it) } }
        receiver = null
        runCatching { cm.bindProcessToNetwork(null) }
        Ecu.network = null
    }

    private fun post(s: State, d: String) {
        main.post { listener?.onState(s, d) }
    }

    private fun armTimeout(ms: Long) {
        timeout?.let { main.removeCallbacks(it) }
        val r = Runnable {
            post(State.FAILED, "timeout")
        }
        timeout = r
        main.postDelayed(r, ms)
    }

    private fun bound(n: Network) {
        if (Ecu.network == n) return  // already bound: avoid a second CONNECTED (second setup request)
        timeout?.let { main.removeCallbacks(it) }
        cm.bindProcessToNetwork(n)
        Ecu.network = n
        post(State.CONNECTED, ssid)
    }

    // ------------------------------------------------------------ Android 10+
    @RequiresApi(Build.VERSION_CODES.Q)
    private fun connectModern() {
        val specifier = WifiNetworkSpecifier.Builder().apply {
            setSsid(ssid)
            setIsHiddenSsid(hidden)
            if (pass.isNotEmpty()) setWpa2Passphrase(pass)
        }.build()
        val request = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .setNetworkSpecifier(specifier)
            .build()
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                main.post { bound(network) }
            }

            override fun onUnavailable() {
                post(State.FAILED, "unavailable")
            }

            override fun onLost(network: Network) {
                if (Ecu.network == network) {
                    Ecu.network = null
                    runCatching { cm.bindProcessToNetwork(null) }
                    post(State.LOST, ssid)
                }
            }
        }
        specCallback = cb
        // 30 s search window; the system shows no dialog for a known specifier after first approval.
        cm.requestNetwork(request, cb, 30_000)
    }

    // ----------------------------------------------------------- Android 8-9
    @Suppress("DEPRECATION")
    private fun connectLegacy() {
        if (!wifi.isWifiEnabled) wifi.isWifiEnabled = true
        val quoted = "\"$ssid\""

        val filter = IntentFilter().apply {
            addAction(WifiManager.NETWORK_STATE_CHANGED_ACTION)
        }
        val rx = object : BroadcastReceiver() {
            override fun onReceive(c: Context, intent: Intent) {
                val info = intent.getParcelableExtra<NetworkInfo>(WifiManager.EXTRA_NETWORK_INFO)
                if (info == null) return
                // Binding is handled by holdLegacyNetwork(); this only reports a drop.
                if (info.state == NetworkInfo.State.DISCONNECTED && Ecu.network != null) {
                    Ecu.network = null
                    post(State.LOST, ssid)
                }
            }
        }
        receiver = rx
        ContextCompat.registerReceiver(ctx, rx, filter, ContextCompat.RECEIVER_NOT_EXPORTED)

        val conf = WifiConfiguration().apply {
            SSID = quoted
            hiddenSSID = hidden
            status = WifiConfiguration.Status.ENABLED
            if (pass.isNotEmpty()) {
                preSharedKey = "\"$pass\""
                allowedKeyManagement.set(WifiConfiguration.KeyMgmt.WPA_PSK)
                allowedProtocols.set(WifiConfiguration.Protocol.RSN)
                allowedPairwiseCiphers.set(WifiConfiguration.PairwiseCipher.CCMP)
                allowedGroupCiphers.set(WifiConfiguration.GroupCipher.CCMP)
            } else {
                allowedKeyManagement.set(WifiConfiguration.KeyMgmt.NONE)
            }
        }
        // configuredNetworks needs location permission on Android 8; without it the list is empty
        // and an old MB-SETUP entry stays behind, which makes addNetwork() return -1.
        if (ContextCompat.checkSelfPermission(ctx, android.Manifest.permission.ACCESS_FINE_LOCATION)
            != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            post(State.FAILED, "ต้องอนุญาตตำแหน่งก่อน (Android 8 ใช้สิทธิ์นี้อ่านรายการ Wi-Fi)")
            return
        }
        val old = wifi.configuredNetworks?.filter { it.SSID == quoted }.orEmpty()
        old.forEach { wifi.removeNetwork(it.networkId) }
        var id = wifi.addNetwork(conf)
        if (id < 0) {
            // Fallback: update the stored entry for the same SSID instead of adding a second one.
            val stored = wifi.configuredNetworks?.firstOrNull { it.SSID == quoted }
                ?: old.firstOrNull()
            android.util.Log.w("MotorBoyWifi", "addNetwork failed, stored=${stored?.networkId}")
            if (stored != null) {
                conf.networkId = stored.networkId
                id = wifi.updateNetwork(conf)
                if (id < 0) id = stored.networkId
            }
        }
        if (id < 0) {
            android.util.Log.e("MotorBoyWifi", "addNetwork and updateNetwork both failed for $quoted")
            post(State.FAILED, "addNetwork (ลองเปิด Wi-Fi ของมือถือเลือก MB-SETUP เองแล้วกดตั้งค่าอีกครั้ง)")
            return
        }
        armTimeout(35_000)
        wifi.disconnect()
        wifi.enableNetwork(id, true)
        wifi.reconnect()
        holdLegacyNetwork()
    }

    /**
     * Legacy (Android 8.x): keep the Wi-Fi network alive with a NetworkRequest (without this,
     * ConnectivityService tears down a Wi-Fi with no internet and the socket bind fails with
     * ENONET). Bind only when the network carries the ECU subnet (192.168.4.0/24). Matching on
     * the SSID or taking "any Wi-Fi" can pick the phone's home network instead.
     */
    private fun holdLegacyNetwork() {
        val request = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .build()
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onLinkPropertiesChanged(network: Network, lp: LinkProperties) {
                if (isEcuLink(lp)) main.post { bound(network) }
            }

            override fun onUnavailable() {
                post(State.FAILED, "ไม่พบเครือข่ายกล่อง 192.168.4.x")
            }

            override fun onLost(network: Network) {
                if (Ecu.network == network) {
                    Ecu.network = null
                    runCatching { cm.bindProcessToNetwork(null) }
                    post(State.LOST, ssid)
                }
            }
        }
        specCallback?.let { runCatching { cm.unregisterNetworkCallback(it) } }
        specCallback = cb
        cm.requestNetwork(request, cb, 30_000)
    }

    private fun isEcuLink(lp: LinkProperties): Boolean = lp.linkAddresses.any { la ->
        val a = la.address
        a is java.net.Inet4Address && a.hostAddress?.startsWith("192.168.4.") == true
    }
}
''',
    'Android_App_Kotlin/app/src/main/res/drawable/ic_launcher_fg.xml': r'''<?xml version="1.0" encoding="utf-8"?>
<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="108dp"
    android:height="108dp"
    android:viewportWidth="108"
    android:viewportHeight="108">
    <!-- K-Line heartbeat glyph -->
    <path
        android:fillColor="#00000000"
        android:pathData="M24,58 L40,58 L46,40 L54,74 L61,50 L66,58 L84,58"
        android:strokeColor="#00E5FF"
        android:strokeLineCap="round"
        android:strokeLineJoin="round"
        android:strokeWidth="5" />
    <path
        android:fillColor="#FF0033"
        android:pathData="M24,80h60v5h-60z" />
</vector>
''',
    'Android_App_Kotlin/app/src/main/res/mipmap-anydpi-v26/ic_launcher.xml': r'''<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@color/mb_bg" />
    <foreground android:drawable="@drawable/ic_launcher_fg" />
</adaptive-icon>
''',
    'Android_App_Kotlin/app/src/main/res/values/strings.xml': r'''<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="app_name">MotorBoy DocTor S.1</string>
    <string name="connecting">กำลังเชื่อมต่อกล่อง…</string>
    <string name="connected">เชื่อมต่อแล้ว</string>
    <string name="failed">เชื่อมต่อไม่สำเร็จ</string>
    <string name="retry">ลองใหม่</string>
    <string name="need_permission">ต้องอนุญาตสิทธิ์ Wi-Fi/ตำแหน่ง เพื่อเชื่อมต่อกล่องอัตโนมัติ</string>
</resources>
''',
    'Android_App_Kotlin/app/src/main/res/values/themes.xml': r'''<?xml version="1.0" encoding="utf-8"?>
<resources>
    <color name="mb_bg">#0A0A12</color>
    <color name="mb_text">#ECEAF4</color>
    <color name="mb_violet">#8B5CFF</color>
    <color name="mb_cyan">#00E5FF</color>
    <color name="mb_red">#FF0033</color>

    <style name="Theme.MotorBoy" parent="Theme.AppCompat.NoActionBar">
        <item name="android:windowBackground">@color/mb_bg</item>
        <item name="android:statusBarColor">@color/mb_bg</item>
        <item name="android:navigationBarColor">@color/mb_bg</item>
        <item name="android:textColor">@color/mb_text</item>
        <item name="colorPrimary">@color/mb_violet</item>
        <item name="colorAccent">@color/mb_cyan</item>
    </style>
</resources>
''',
    'Android_App_Kotlin/app/src/main/res/xml/network_security_config.xml': r'''<?xml version="1.0" encoding="utf-8"?>
<network-security-config>
    <!-- The box is reached by its LAN IP (home Wi-Fi) or 192.168.4.1 (setup AP), which can't be
         listed as a wildcard. Cleartext is allowed, but SecureWebViewClient only lets the page
         talk to the box's own host; every other host is blocked. -->
    <base-config cleartextTrafficPermitted="true" />
</network-security-config>
''',
    'Android_App_Kotlin/gradle/wrapper/gradle-wrapper.properties': r'''distributionBase=GRADLE_USER_HOME
distributionPath=wrapper/dists
distributionUrl=https\://services.gradle.org/distributions/gradle-8.7-bin.zip
networkTimeout=10000
validateDistributionUrl=true
zipStoreBase=GRADLE_USER_HOME
zipStorePath=wrapper/dists
''',
    'ESP8266_Firmware/.gitignore': r'''.pio/
.vscode/
include/secrets.h
''',
    'ESP8266_Firmware/platformio.ini': r'''; MotorBoy ECU Ecosystem V@@VERSION@@ - ESP8266 firmware
; Flash layout: 4MB flash, 2MB sketch (OTA-capable) + 2MB LittleFS  (eagle.flash.4m2m.ld)

[platformio]
default_envs = nodemcuv2

[env]
platform = espressif8266@^4.2.1
framework = arduino
board_build.filesystem = littlefs
board_build.ldscript = eagle.flash.4m2m.ld
board_build.f_cpu = 160000000L
board_build.flash_mode = dio
monitor_speed = 115200
upload_speed = 460800
lib_deps =
    bblanchon/ArduinoJson@^6.21.5
build_flags =
    -D MOTORBOY_VERSION=\"@@VERSION@@\"
    -D PIO_FRAMEWORK_ARDUINO_ESPRESSIF_SDK305
    -Wall
    -Wno-unused-variable

[env:nodemcuv2]
board = nodemcuv2

; Demo firmware for bench / app / OTA tests (no K-Line). Setup code: DEMO2026.
; Bump MOTORBOY_VERSION whenever this env changes: the app skips a manifest with an unchanged version.
[env:nodemcuv2_demo]
board = nodemcuv2
build_flags =
    -D MB_DEMO=1
    -D MOTORBOY_VERSION=\"demo-0.1.8\"
    -D PIO_FRAMEWORK_ARDUINO_ESPRESSIF_SDK305
    -Wall
    -Wno-unused-variable

[env:d1_mini]
board = d1_mini

[env:esp12e]
board = esp12e
''',
    'ESP8266_Firmware/data/index.html': r'''<!doctype html>
<html lang="th">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#090c10">
<meta name="color-scheme" content="dark">
<title>MotorBoy DocTor S.1 · K-Line ECU</title>
<style>
:root{
  --bg:#090c10; --card:#11161f; --line:#1e2838;
  --cy:#00f0ff; --red:#ff2a4b; --amb:#ffb800; --grn:#00e676;
  --txt:#d8e2f0; --dim:#6b7a90;
  --mono:Consolas,"Courier New",monospace;
  --sans:system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans Thai",sans-serif;
}
*{box-sizing:border-box}
html,body{margin:0;min-height:100%}
body{
  background-color:var(--bg);
  background-image:
    repeating-linear-gradient(45deg,rgba(255,255,255,.012) 0 2px,transparent 2px 4px),
    linear-gradient(rgba(0,240,255,.035) 1px,transparent 1px),
    linear-gradient(90deg,rgba(0,240,255,.035) 1px,transparent 1px);
  background-size:auto,24px 24px,24px 24px;
  color:var(--txt);font:14px/1.4 var(--sans);-webkit-tap-highlight-color:transparent;
  padding:64px 0 86px;
}
button{font:inherit;color:inherit}
.mono{font-family:var(--mono)}
.wrap{max-width:520px;margin:0 auto;padding:0 12px}

/* top bar */
.top{position:fixed;top:0;left:0;right:0;z-index:10;height:52px;display:flex;align-items:center;justify-content:space-between;
  padding:0 14px;background:rgba(9,12,16,.94);border-bottom:1px solid var(--line);backdrop-filter:blur(6px)}
.top{gap:10px}
.brand{font-weight:800;letter-spacing:.06em;font-size:12px;white-space:nowrap;flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis}
.pill{white-space:nowrap;flex:0 0 auto;max-width:55%;min-width:0;overflow:hidden}
.brand b{color:var(--cy)}
.pill{display:flex;align-items:center;gap:8px;border:1px solid var(--line);background:var(--card);border-radius:999px;
  padding:6px 12px;font:600 11px var(--mono);letter-spacing:.08em;cursor:pointer}
.dot{width:8px;height:8px;border-radius:50%;background:var(--dim)}
.pill.on .dot{background:var(--grn);box-shadow:0 0 8px var(--grn);animation:pulse 1.6s infinite}
.pill.wait .dot{background:var(--amb);animation:pulse 1s infinite}
.pill.off .dot{background:var(--red)}
.pill.demo .dot{background:var(--cy);box-shadow:0 0 8px var(--cy);animation:pulse 2s infinite}
@keyframes pulse{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.35;transform:scale(.8)}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}

@media (max-width:400px){ .brand .sub{display:none} .brand{font-size:11px;letter-spacing:.02em} .pill{font-size:10px;padding:5px 9px;gap:6px} .top{padding:0 10px;gap:8px} }
/* 320-360 px phones: keep brand + status pill on one row without overlapping */
@media (max-width:360px){ .brand{font-size:10px;letter-spacing:0} .pill{font-size:9px;padding:4px 7px;gap:5px} .pill .dot{width:6px;height:6px} .top{padding:0 8px;gap:6px} }

/* bottom tabs */
.tabs{position:fixed;bottom:0;left:0;right:0;z-index:10;display:grid;grid-template-columns:repeat(4,1fr);
  background:rgba(9,12,16,.96);border-top:1px solid var(--line);padding-bottom:env(safe-area-inset-bottom)}
.tab{background:none;border:0;padding:10px 4px 12px;display:flex;flex-direction:column;align-items:center;gap:4px;
  color:var(--dim);font:700 10px var(--mono);letter-spacing:.12em;cursor:pointer;min-height:56px}
.tab svg{width:22px;height:22px;stroke:currentColor;fill:none;stroke-width:2}
.tab.act{color:var(--cy);text-shadow:0 0 10px rgba(0,240,255,.5)}

/* cards */
.card{position:relative;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px;margin-bottom:12px}
.card::before{content:"";position:absolute;left:-1px;top:-1px;bottom:-1px;width:3px;background:var(--cy);border-radius:8px 0 0 8px}
.card.warn::before{background:var(--amb)} .card.crit::before{background:var(--red)} .card.ok::before{background:var(--grn)}
.lbl{font-size:10px;letter-spacing:.14em;color:var(--dim);text-transform:uppercase;font-weight:700}
.val{font:700 26px var(--mono);margin-top:4px;color:var(--cy);text-shadow:0 0 12px rgba(0,240,255,.25)}
.val small{font-size:12px;color:var(--dim);font-weight:600;margin-left:4px}
.na{color:var(--dim)!important;text-shadow:none!important;font-size:18px}
.bar{height:6px;background:#0b0f15;border:1px solid var(--line);border-radius:4px;overflow:hidden;margin-top:8px}
.bar i{display:block;height:100%;width:0;background:linear-gradient(90deg,var(--cy),#7af7ff);transition:width .25s}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.grid2 .card{margin:0}

/* telemetry */
.hero{text-align:center;padding:12px 14px 10px}
.gauge{width:100%;max-width:340px;display:block;margin:0 auto}
.rpm{font:800 44px var(--mono);margin-top:-30px;letter-spacing:.02em;color:var(--cy);text-shadow:0 0 18px rgba(0,240,255,.35)}
.rpm small{font-size:12px;color:var(--dim);letter-spacing:.14em;margin-left:6px}
.strip{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:10px;border-top:1px solid var(--line);padding-top:10px}
.strip div{text-align:center}
.strip .val{font-size:18px}
.nosig{display:none;margin-top:8px;color:var(--amb);font:600 12px var(--mono);letter-spacing:.08em}
.nosig.show{display:block}

/* dtc */
.hdr{display:flex;justify-content:space-between;align-items:center;margin:4px 2px 10px}
.count{font:800 22px var(--mono)}
.count.hot{color:var(--red);text-shadow:0 0 12px rgba(255,42,75,.45)}
.dtc{border-left:3px solid var(--line)}
.dtc.current{border-left-color:var(--red)} .dtc.stored{border-left-color:var(--amb)} .dtc.clean{border-left-color:var(--grn)}
.row{display:flex;justify-content:space-between;align-items:center;gap:10px}
.badge{font:700 10px var(--mono);letter-spacing:.1em;padding:3px 8px;border-radius:4px;border:1px solid}
.badge.red{color:var(--red);border-color:var(--red);background:rgba(255,42,75,.1)}
.badge.amb{color:var(--amb);border-color:var(--amb);background:rgba(255,184,0,.1)}
.badge.grn{color:var(--grn);border-color:var(--grn);background:rgba(0,230,118,.1)}
.badge.cy{color:var(--cy);border-color:var(--cy);background:rgba(0,240,255,.08)}
.desc{color:var(--dim);font-size:12px;margin-top:6px}

/* buttons */
.btn{width:100%;min-height:48px;border-radius:8px;border:1px solid;background:transparent;font:800 13px var(--mono);
  letter-spacing:.12em;cursor:pointer;margin-top:10px;transition:filter .15s}
.btn:disabled{opacity:.35;cursor:not-allowed;box-shadow:none!important}
.btn-red{border-color:var(--red);color:#fff;background:linear-gradient(180deg,rgba(255,42,75,.35),rgba(255,42,75,.15));box-shadow:0 0 18px rgba(255,42,75,.45)}
.btn-cy{border-color:var(--cy);color:#00131a;background:linear-gradient(180deg,#34f5ff,#00c8d6);box-shadow:0 0 18px rgba(0,240,255,.35)}
.btn-out{border-color:var(--cy);color:var(--cy);background:transparent}
.sel{width:100%;min-height:44px;border-radius:8px;border:1px solid var(--cy);background:#07111c;color:var(--txt);font:600 14px var(--mono);padding:8px;margin:6px 0 8px}
.btn-out-red{border-color:var(--red);color:var(--red);background:transparent}
.btn:not(:disabled):active{filter:brightness(1.25)}

/* flasher */
.safe{display:flex;justify-content:space-between;align-items:center;gap:10px}
.safe.lock{border-color:rgba(255,42,75,.5)}
.safe .big{font:800 18px var(--mono)}
.safe .big.g{color:var(--grn);text-shadow:0 0 10px rgba(0,230,118,.4)}
.safe .big.r{color:var(--red);text-shadow:0 0 10px rgba(255,42,75,.45)}
.drop{display:block;margin-top:10px;border:1px dashed #2a3a50;border-radius:8px;padding:16px;text-align:center;cursor:pointer;background:#0d121a}
.drop:hover,.drop.over{border-color:var(--cy)}
.drop input{display:none}
.stripe{height:14px;margin-top:10px;border-radius:4px;border:1px solid var(--line);background:#0b0f15;overflow:hidden}
.stripe i{display:block;height:100%;width:0;background:repeating-linear-gradient(45deg,var(--cy) 0 10px,#0096a3 10px 20px);
  background-size:28px 28px;animation:stripes 1s linear infinite;transition:width .3s}
@keyframes stripes{to{background-position:28px 0}}
.term{margin-top:12px;height:180px;overflow:auto;background:#05080c;border:1px solid var(--line);border-radius:8px;
  padding:10px;font:12px/1.5 var(--mono);color:#9fe9ff;white-space:pre-wrap}
.term .w{color:var(--amb)} .term .e{color:var(--red)} .term .s{color:var(--grn)} .term .t{color:var(--dim)}
.chip{display:inline-block;font:700 11px var(--mono);padding:3px 8px;border:1px solid var(--line);border-radius:4px;color:var(--dim);margin:6px 6px 0 0}
.chip.on{color:var(--grn);border-color:var(--grn)}
.hide{display:none!important}
.hcard{display:flex;justify-content:space-between;align-items:flex-start;gap:10px}
.hcard .nm{font-weight:700}
.hcard .det{color:var(--dim);font-size:12px;margin-top:4px}
.sumrow{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin:10px 0}
.sumrow div{border:1px solid var(--line);border-radius:6px;text-align:center;padding:8px 2px;font:700 18px var(--mono)}
.sumrow small{display:block;font:600 9px var(--mono);letter-spacing:.1em;color:var(--dim)}
.seg{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-top:10px}
.seg-b{border:1px solid var(--line);background:transparent;border-radius:6px;padding:8px 0;font:700 11px var(--mono);color:var(--dim);cursor:pointer}
.seg-b.act{color:var(--cy);border-color:var(--cy);background:rgba(0,240,255,.08)}
.ckgrid{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:10px}
.ckgrid div{border:1px solid var(--line);border-radius:6px;padding:6px 8px;min-width:0}
.ckgrid small{display:block;font:700 9px var(--mono);letter-spacing:.1em;color:var(--dim)}
.ckgrid b{font:700 14px var(--mono);overflow-wrap:anywhere}
.disc{font-size:12px;color:var(--amb);border:1px solid rgba(255,184,0,.35);border-radius:6px;padding:8px 10px;margin:10px 0;background:rgba(255,184,0,.06)}
</style>
</head>
<body>

<header class="top">
  <div class="brand">MOTORBOY <b>DOCTOR S.1</b><span class="sub"> · K-LINE</span></div>
  <button id="pill" class="pill off" type="button" aria-live="polite"><span class="dot"></span><span id="pill-txt">OFFLINE</span></button>
</header>

<main class="wrap">

  <!-- ============ VIEW 1: TELEMETRY ============ -->
  <section id="v-tele">
    <div class="card hero">
      <svg class="gauge" viewBox="0 0 300 170" role="img" aria-label="Tachometer">
        <defs>
          <linearGradient id="gg" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" stop-color="#00f0ff"/>
            <stop offset="0.6" stop-color="#ffb800"/>
            <stop offset="0.85" stop-color="#ff2a4b"/>
          </linearGradient>
        </defs>
        <path d="M 20 150 A 130 130 0 0 1 280 150" fill="none" stroke="#1a2232" stroke-width="16" stroke-linecap="round"/>
        <path id="garc" d="M 20 150 A 130 130 0 0 1 280 150" fill="none" stroke="url(#gg)" stroke-width="16" stroke-linecap="round"
              stroke-dasharray="408.4" stroke-dashoffset="408.4" style="transition:stroke-dashoffset .2s linear;filter:drop-shadow(0 0 6px rgba(0,240,255,.35))"/>
        <g font-family="Consolas,'Courier New',monospace" font-size="11" fill="#6b7a90" text-anchor="middle">
          <text x="20" y="168">0</text><text x="150" y="30">7K</text><text x="280" y="168">14K</text>
        </g>
      </svg>
      <div class="rpm"><span id="rpm">----</span><small>RPM</small></div>
      <div class="strip">
        <div><div class="lbl">SPEED (km/h)</div><div class="val na" id="spd">N/A</div></div>
        <div><div class="lbl">GEAR</div><div class="val na" id="gear">N/A</div></div>
        <div><div class="lbl">IGNITION ADVANCE (°)</div><div class="val" id="ign">--</div></div>
      </div>
      <div class="nosig" id="nosig">NO ECU SIGNAL · แตะสถานะด้านบนเพื่อเชื่อมต่อ</div>
    </div>

    <div class="grid2">
      <div class="card"><div class="lbl">TPS (%)</div><div class="val" id="tps">--<small>%</small></div><div class="bar"><i id="tps-b"></i></div></div>
      <div class="card"><div class="lbl">ECT (°C)</div><div class="val" id="ect">--<small>°C</small></div><div class="bar"><i id="ect-b"></i></div></div>
      <div class="card"><div class="lbl">IAT (°C) · MAP (kPa)</div><div class="val na" id="iat">N/A</div><div class="lbl" style="margin-top:6px">MAP: <span class="na">N/A</span></div></div>
      <div class="card"><div class="lbl">BATTERY VOLTAGE (V)</div><div class="val" id="bat">--<small>V</small></div></div>
      <div class="card"><div class="lbl">INJECTOR PULSE (ms)</div><div class="val" id="inj">--<small>ms</small></div></div>
      <div class="card"><div class="lbl">O2 SENSOR (V)</div><div class="val" id="o2">--<small>V</small></div></div>
    </div>
  </section>

  <!-- ============ VIEW 2: DTC ============ -->
  <section id="v-dtc" class="hide">
    <div class="hdr">
      <div><div class="lbl">ACTIVE FAULTS</div><div class="count" id="dtc-count">--</div></div>
      <span class="chip" id="dtc-time">ยังไม่ได้อ่าน</span>
    </div>
    <div id="dtc-list"></div>
    <button class="btn btn-out" id="btn-read" type="button">REFRESH / READ CODES</button>
    <button class="btn btn-red" id="btn-clear" type="button" disabled>CLEAR DTC CODES</button>
    <p class="desc" style="margin-top:12px">คำอธิบายรหัสยังว่างจนกว่าจะมีตารางที่ยืนยันแล้วจาก spec ของรุ่น ECU</p>
  </section>

  <!-- ============ VIEW 4: HEALTH ============ -->
  <section id="v-health" class="hide">
    <div class="disc">เกณฑ์ตรวจเป็นค่าร่าง ยังไม่ได้ยืนยันกับ ECU จริง เฟิร์มแวร์ไม่ได้ทำ diagnostic เอง หน้านี้ประเมินจากข้อมูล live ที่เห็นบนเบราว์เซอร์ ทำขณะเครื่องติดเพื่อให้ TPS และ O2 มีข้อมูลพอ</div>
    <button class="btn btn-cy" id="btn-scan" type="button">RUN HEALTH SCAN (10 s)</button>
    <div class="stripe hide" id="scan-wrap"><i id="scan-bar"></i></div>
    <div class="desc" id="scan-txt">พร้อมตรวจ</div>
    <div class="sumrow" id="health-sum"></div>
    <div id="health-list"></div>
  </section>

  <!-- ============ VIEW 3: FLASHER ============ -->
  <section id="v-flash" class="hide">
    <div class="card safe" id="safe-card">
      <div><div class="lbl">BATTERY SAFETY</div><div class="big" id="safe-txt">--</div></div>
      <div class="val" style="font-size:20px" id="safe-v">--<small>V</small></div>
    </div>

    <div class="card">
      <div class="lbl">ECU MODEL ID</div>
      <div class="val mono" style="font-size:18px" id="ecu-id">—</div>
      <div class="desc" id="ecu-model">รุ่น: UNKNOWN · ยังไม่มีตารางแมปรุ่น</div>
    </div>

    <div class="card" id="file-card">
      <div class="lbl">FIRMWARE FILE (.BIN)</div>
      <label class="drop" id="drop">
        <input type="file" id="file" accept=".bin,application/octet-stream">
        <div id="file-name">แตะเพื่อเลือกไฟล์ .bin หรือวางไฟล์ที่นี่</div>
        <div class="desc mono" id="file-size">ขนาดที่รองรับ: 32 / 48 / 64 / 96 / 128 / 192 / 256 / 384 KB</div>
      </label>
      <div id="file-badges"></div>
    </div>

    <div class="card hide" id="prof-card">
      <div class="lbl">โปรไฟล์ ECU · จับคู่อัตโนมัติ (แอป)</div>
      <div class="desc mono">ECM ID: <span id="prof-ecm">—</span></div>
      <div class="desc mono">ขนาดไฟล์: <span id="prof-size">—</span></div>
      <div class="desc" id="prof-match">เชื่อมต่อ ECU เพื่อจับคู่โปรไฟล์</div>
      <label class="lbl" for="prof-model">ชื่อรุ่นรถ (ถ้ารู้)</label>
      <input id="prof-model" class="sel" type="text" maxlength="40" placeholder="เช่น Honda Civic 2001">
      <input id="prof-year" class="sel" type="text" maxlength="12" placeholder="ปี เช่น 2001-2003">
      <input id="prof-code" class="sel" type="text" maxlength="32" placeholder="รหัสกล่อง ECU (ถ้ารู้)">
      <button class="btn btn-cy" id="btn-prof-save" type="button" disabled>บันทึกโปรไฟล์นี้</button>
      <div class="desc mono" id="prof-next"></div>
      <button class="btn btn-out" id="btn-prof-reset" type="button">เริ่มรอบใหม่ (นับเป็น read0)</button>
      <button class="btn btn-out" id="btn-prof-export" type="button">ส่งออกข้อมูลที่เรียนรู้ (Downloads)</button>
      <div class="desc mono" id="prof-msg"></div>
    </div>

    <div class="card hide" id="ota-card">
      <div class="lbl">OTA · อัปเดตผ่านแอป</div>
      <div class="desc" id="ota-note">ยังไม่ได้ตรวจ</div>
      <div class="desc mono" id="ota-prog"></div>
      <button class="btn btn-out" id="btn-ota-check" type="button">ตรวจไฟล์อัปเดต</button>
      <label class="lbl" for="ota-ver">เลือกเวอร์ชัน (ใหม่หรือย้อนกลับ)</label>
      <select id="ota-ver" class="sel" aria-label="เลือกเวอร์ชันเฟิร์มแวร์"></select>
      <div class="desc" id="ota-warn"></div>
      <button class="btn btn-out" id="btn-ota-get" type="button" disabled>ดาวน์โหลดเวอร์ชันที่เลือก</button>
      <button class="btn btn-cy" id="btn-ota-push" type="button" disabled>ส่งอัปเดตเข้า ECU</button>
    </div>

    <div class="card" id="ck-card">
      <div class="row"><div class="lbl">CHECKSUM</div><span class="badge cy" id="ck-badge">ยังไม่ตรวจ</span></div>
      <div class="seg" role="group" aria-label="Checksum algorithm">
        <button class="seg-b act" data-algo="auto" type="button">AUTO</button>
        <button class="seg-b" data-algo="16" type="button">SUM16</button>
        <button class="seg-b" data-algo="32" type="button">SUM32</button>
      </div>
      <div class="ckgrid">
        <div><small>OFFSET (ตำแหน่งค่า checksum)</small><b id="ck-off">--</b></div>
        <div><small>STORED (ค่าในไฟล์)</small><b id="ck-stored">--</b></div>
        <div><small>SUM16</small><b id="ck-v16">--</b></div>
        <div><small>SUM32</small><b id="ck-v32">--</b></div>
      </div>
      <div class="desc" id="ck-note">เลือกไฟล์ .bin ก่อน</div>
      <button class="btn btn-out" id="btn-ck" type="button" disabled>CHECK (AUTO)</button>
      <button class="btn btn-out-red" id="btn-fix" type="button" disabled>FIX CHECKSUM</button>
    </div>

    <div class="card">
      <div class="row"><div class="lbl">PROGRESS</div><div class="mono" id="pct">0%</div></div>
      <div class="stripe"><i id="pbar"></i></div>
      <div class="desc" id="stage">พร้อม</div>
      <div class="desc mono" id="mode-txt" style="font-size:.72rem">โหมดกล่อง: —</div>
      <button class="btn btn-cy" id="btn-write" type="button" disabled title="ล็อก: ยังไม่ทดสอบบนโต๊ะกับกล่องจริง">WRITE ECU FLASH (LOCKED)</button>
      <button class="btn btn-out" id="btn-read-ecu" type="button">READ / BACKUP ECU (.BIN)</button>
      <button class="btn btn-out" id="btn-save-dump" type="button" disabled>SAVE LAST DUMP (.BIN)</button>
      <button class="btn btn-out" id="btn-save-upload" type="button" disabled>SAVE UPLOADED FILE (.BIN)</button>
      <button class="btn btn-out-red" id="btn-recovery" type="button" disabled>RECOVERY (SAFE-SPEED)</button>
      <button class="btn btn-cy hide" id="btn-resume" type="button" disabled title="ทำต่อจากจุดที่เขียนล้ม (ไม่ลบ ECU ใหม่) ล็อกเหมือน WRITE จนกว่าจะทดสอบบนโต๊ะ">ทำต่อจากจุดที่ล้ม (LOCKED)</button>
      <button class="btn btn-out hide" id="btn-dismiss" type="button">ปิดรายการงาน</button>
      <button class="btn btn-out-red hide" id="btn-abort" type="button">ABORT</button>
    </div>

    <div class="term" id="term" aria-label="Terminal log"></div>
  </section>

</main>

<nav class="tabs" aria-label="Views">
  <button class="tab act" data-v="tele" type="button">
    <svg viewBox="0 0 24 24"><path d="M3 14a9 9 0 0 1 18 0"/><path d="M12 14l4-4"/><circle cx="12" cy="14" r="1.5"/></svg>TELEMETRY</button>
  <button class="tab" data-v="dtc" type="button">
    <svg viewBox="0 0 24 24"><path d="M12 3l9 16H3z"/><path d="M12 10v4M12 17h.01"/></svg>DTC CODES</button>
  <button class="tab" data-v="flash" type="button">
    <svg viewBox="0 0 24 24"><path d="M13 2L4 14h7l-1 8 9-12h-7z"/></svg>FLASHER</button>
  <button class="tab" data-v="health" type="button">
    <svg viewBox="0 0 24 24"><path d="M3 12h4l2-5 4 10 2-5h6"/></svg>HEALTH</button>
</nav>

<script>
/* =====================================================================
 * ECU_ADAPTER — the ONLY module that talks to the firmware.
 * Transport: REST polling (the firmware has no WebSocket endpoint).
 * Every request carries X-MotorBoy-App; token comes from
 * sessionStorage, or the Android bridge window.MotorBoyNative.token().
 *
 * To remap JSON keys: edit keyMap below (firmware key -> UI key).
 * To use another backend: implement an object with the same method
 * names and return the same shapes; the UI does not change.
 * ===================================================================== */
const ECU_ADAPTER = (() => {
  const TOKEN_KEY = 'mb.token';
  let token = '';
  // sessionStorage can throw on file:// or in privacy modes; fall back to memory only.
  const store = {
    get() { try { return sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; } },
    set(v) { try { sessionStorage.setItem(TOKEN_KEY, v); } catch (e) {} },
  };

  // No token in the URL (it would leak into history and bookmarks). The Android app supplies it
  // through the bridge; the session copy is only for an app shell that stores it.
  function initToken() {
    const native = window.MotorBoyNative && typeof MotorBoyNative.token === 'function' ? MotorBoyNative.token() : '';
    token = native || store.get();
    return token;
  }

  async function req(method, path, body) {
    const r = await fetch(path, { method, headers: { 'X-MotorBoy-App': token }, body });
    if (!r.ok) {
      let msg = 'HTTP ' + r.status;
      try { const j = await r.json(); if (j && j.error) msg = j.error; } catch (e) {}
      const err = new Error(msg); err.status = r.status; throw err;
    }
    return r.json();
  }

  return {
    name: 'rest',
    init: initToken,
    hasToken: () => !!token,
    headers: () => ({ 'X-MotorBoy-App': token }),
    // GET /api/status -> { link:{ecu,id,live,ok,err,rtt}, job:{kind,state,stage,pct,msg}, files:{...} }
    status: () => req('GET', '/api/status'),
    // GET /api/live?since=seq -> { ecu, seq, rpm, tps, bat, ect, o2, ign, inj, ... }
    live: (since) => req('GET', '/api/live?since=' + (since | 0)),
    // POST /api/connect (init K-Line), POST /api/livemode?on=1|0
    connect: () => req('POST', '/api/connect'),
    liveMode: (on) => req('POST', '/api/livemode?on=' + (on ? 1 : 0)),
    // GET /api/dtc -> { ok, codes:[{code, active}] }
    readDtc: () => req('GET', '/api/dtc'),
    clearDtc: () => req('POST', '/api/dtc/clear'),
    // POST /api/upload (multipart field "file") -> { ok, size, sizeKB }
    upload(file) { const fd = new FormData(); fd.append('file', file, 'upload.bin'); return req('POST', '/api/upload', fd); },
    // POST /api/checksum?mode=analyze|fix&algo=auto|16|32 -> { ok, size, sizeKB, sizeOk, valid, valid16, valid32, algo, fixed, stored }
    checksum: (mode, algo) => req('POST', '/api/checksum?mode=' + (mode === 'fix' ? 'fix' : 'analyze') + '&algo=' + (algo === '16' || algo === '32' ? algo : 'auto')),
    startFlash: (recovery) => req('POST', '/api/flash/start' + (recovery ? '?recovery=1' : '')),
    startDump: () => req('POST', '/api/dump/start'),
    abort: () => req('POST', '/api/abort'),
    // POST /api/flash/resume: continue a write that failed mid-way (no second erase). POST /api/job/dismiss: clear a finished job.
    resume: () => req('POST', '/api/flash/resume'),
    dismiss: () => req('POST', '/api/job/dismiss'),
    downloadPath: (which) => '/api/download?f=' + which,
    // firmware key -> UI key. Edit if livemap.json renames channels.
    keyMap: { rpm: 'rpm', tps: 'tps', bat: 'bat', ect: 'ect', o2: 'o2', ign: 'ign', inj: 'inj' },
  };
})();

/* =====================================================================
 * DEMO — offline simulator with the same method shapes as ECU_ADAPTER.
 * Used on file:// or after repeated link failures. Values are fake.
 * ===================================================================== */
// ล็อกปุ่มเขียน ECU จนกว่าจะทดสอบบนโต๊ะกับกล่องจริงผ่าน (README: การเขียน ECU จริงยังไม่ได้ยืนยันบนฮาร์ดแวร์)
const WRITE_LOCKED = true;
const DEMO = (() => {
  const t0 = Date.now();
  let connected = false, liveOn = false, file = null, checked = null;
  let job = { kind: 'none', state: 'idle', stage: '', pct: 0, done: 0, total: 0, msg: '' };
  let timer = null;
  let dumpDone = false;  // a finished READ/BACKUP stays on the box until the next read
  let dtcCodes = [{ code: 12, active: true }, { code: 37, active: false }];
  const KB_OK = [32, 48, 64, 96, 128, 192, 256, 384];
  const wait = (ms, v) => new Promise(r => setTimeout(() => r(v), ms));
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

  function runJob(kind, msg) {
    job = { kind, state: 'running', stage: 'simulate', pct: 0, done: 0, total: 100, msg };
    clearInterval(timer);
    timer = setInterval(() => {
      job.pct = clamp(job.pct + 4, 0, 100); job.done = job.pct;
      if (job.pct >= 100) {
        clearInterval(timer); job.state = 'done'; job.msg = 'SIMULATION: เสร็จ (ไม่มีการเขียน ECU จริง)';
        if (job.kind === 'dump') dumpDone = true;
      }
    }, 300);
  }

  return {
    name: 'demo',
    init: () => '',
    hasToken: () => true,
    status: () => wait(80, (() => {
      const mode = (job.state === 'running') ? ((job.kind === 'dump' || job.stage === 'info' || job.stage === 'backup') ? 'reading' : 'flash_session') : 'idle';
      return {
        link: { ecu: connected, id: connected ? '8E1A002C' : '', live: liveOn, ok: 1, err: 0, rtt: 42 },
        job: { ...job }, files: { upload: file ? file.size : 0, dump: dumpDone ? 1 : 0, backup: 0 },
        mode, allowed: boxAllowedList(mode),
      };
    })()),
    live: () => wait(40, (() => {
      const t = (Date.now() - t0) / 1000;
      const rpm = 1100 + 5200 * (0.5 + 0.5 * Math.sin(t / 2.4)) + 140 * Math.sin(t * 7);
      return {
        ecu: connected, seq: Math.floor(t * 4),
        rpm: connected ? Math.round(rpm) : 0,
        tps: connected ? clamp(Math.round(18 + 16 * (0.5 + 0.5 * Math.sin(t / 1.7))), 0, 100) : 0,
        bat: connected ? +(13.8 + 0.25 * Math.sin(t / 5)).toFixed(1) : 0,
        ect: connected ? Math.round(84 + 3 * Math.sin(t / 9)) : 0,
        o2: connected ? +(0.2 + 0.7 * (0.5 + 0.5 * Math.sin(t * 3))).toFixed(2) : 0,
        ign: connected ? +(12 + 14 * (0.5 + 0.5 * Math.sin(t / 3))).toFixed(1) : 0,
        inj: connected ? +(2 + 3 * (0.5 + 0.5 * Math.sin(t / 2))).toFixed(2) : 0,
      };
    })()),
    connect: () => wait(300, (connected = true, { ok: true })),
    liveMode: (on) => wait(50, (liveOn = !!on && connected, { ok: true })),
    readDtc: () => wait(200, { ok: true, codes: dtcCodes.map(c => ({ ...c })) }),
    clearDtc: () => wait(200, (dtcCodes = [], { ok: true })),
    upload: (f) => wait(200, (file = { name: f.name, size: f.size }, checked = null, { ok: true, size: f.size, sizeKB: Math.round(f.size / 1024) })),
    checksum: (mode, algo) => wait(200, (() => {
      const kb = Math.round(file.size / 1024);
      const sizeOk = KB_OK.includes(kb) && file.size % 1024 === 0;
      const broken = /bad|broken/i.test(file.name);
      // a fix is tied to the algorithm it was computed with, like the real file would be
      if (sizeOk && mode === 'fix' && broken) { file.fixedWith = algo === '32' ? '32' : '16'; }
      const want = algo === '32' ? '32' : '16';
      const valid = sizeOk && (!broken || file.fixedWith === want);
      const algoName = !valid ? 'none' : (want === '32' ? 'SUM32' : 'SUM16');
      return { ok: true, size: file.size, sizeKB: kb, sizeOk, valid,
        valid16: valid && want === '16', valid32: valid && want === '32',
        algo: algoName, fixed: !!file.fixedWith && valid, stored: valid ? 0x1234 : 0x9999 };
    })()),
    startFlash: () => wait(120, (runJob('flash', 'SIMULATION: จำลองการเขียน'), { ok: true })),
    startDump: () => wait(120, (runJob('dump', 'SIMULATION: จำลองการดูด'), { ok: true })),
    abort: () => wait(50, (clearInterval(timer), job.state = 'aborted', job.msg = 'ยกเลิกแล้ว', { ok: true })),
    resume: () => wait(120, (runJob('flash', 'SIMULATION: ทำต่อจากจุดที่ล้ม'), { ok: true })),
    dismiss: () => wait(20, (job.state = 'idle', job.msg = '', { ok: true })),
    downloadPath: (which) => '/api/download?f=' + which,
    keyMap: ECU_ADAPTER.keyMap,
  };
})();

/* =====================================================================
 * APP
 * ===================================================================== */
const $ = (id) => document.getElementById(id);
const S = {
  backend: ECU_ADAPTER, demo: false, view: 'tele', wantDump: false,
  status: null, live: null, seq: 0, connected: false,
  netFail: 0, lastJob: '', fileInfo: null, dtcRead: false,
  fileName: '', fileSize: 0, fileLoaded: false,
};
const LOCK_V = 12.2;

// Box mode table. C++ copy: include/box_mode.h (authoritative). In live mode the UI uses the list the firmware
// sends in /api/status.allowed. This JS copy is used only by the demo simulator. Keep rows and columns in sync.
// Columns: idle, reading, flash_session, write_failed, stuck, ota.
const BOX_MODES = ['idle', 'reading', 'flash_session', 'write_failed', 'stuck', 'ota'];
const BOX_TABLE = {
  status: [1, 1, 1, 1, 1, 1], map_get: [1, 1, 1, 1, 1, 1],
  connect: [1, 0, 0, 0, 1, 0], live: [1, 0, 0, 0, 0, 0],
  dtc_read: [1, 0, 0, 0, 0, 0], dtc_clear: [1, 0, 0, 0, 0, 0],
  checksum: [1, 1, 0, 1, 1, 0], checksum_fix: [1, 0, 0, 0, 0, 0],
  upload: [1, 0, 0, 0, 0, 0], map_set: [1, 0, 0, 0, 0, 0],
  dump_start: [1, 0, 0, 0, 0, 0], flash_start: [1, 0, 0, 0, 0, 0],
  flash_resume: [0, 0, 0, 1, 0, 0], abort: [0, 1, 0, 0, 0, 0],
  dismiss: [1, 0, 0, 0, 0, 0], download: [1, 0, 0, 1, 1, 0], ota: [1, 0, 0, 0, 0, 0],
};
function boxAllowedList(mode) {
  const col = BOX_MODES.indexOf(mode);
  return Object.keys(BOX_TABLE).filter(c => BOX_TABLE[c][col] === 1);
}
const BOX_MODE_TXT = {
  idle: 'พร้อม', reading: 'กำลังอ่าน ECU (ยกเลิกได้)', flash_session: 'กำลังแฟลช ECU (ห้ามสั่งอื่น)',
  write_failed: 'เขียนล้มกลางทาง (ทำต่อได้)', stuck: 'ECU อาจค้าง (ห้ามสั่งอื่น)', ota: 'กำลังอัปเดตเฟิร์มแวร์',
};
const GAUGE_LEN = 408.4;
const KB_OK = [32, 48, 64, 96, 128, 192, 256, 384];

function log(text, cls) {
  const t = $('term');
  const ts = new Date().toLocaleTimeString('en-GB');
  const span = document.createElement('span');
  span.className = cls || '';
  span.textContent = '[' + ts + '] ' + text + '\n';
  t.appendChild(span);
  t.scrollTop = t.scrollHeight;
}

function normalizeLive(raw) {
  const out = {};
  for (const [fw, ui] of Object.entries(S.backend.keyMap)) {
    out[ui] = typeof raw[fw] === 'number' ? raw[fw] : null;
  }
  out.ecu = !!raw.ecu;
  return out;
}

function setPill(state, text) {
  const p = $('pill');
  p.className = 'pill ' + state;
  $('pill-txt').textContent = text;
}

/* ---------- telemetry ---------- */
function renderLive() {
  const L = S.live;
  const on = S.connected && L && L.ecu;
  $('nosig').classList.toggle('show', !on);
  const fmt = (v, d) => (on && v != null) ? v.toFixed(d) : '--';
  const rpm = on && L.rpm != null ? Math.round(L.rpm) : null;
  $('rpm').textContent = rpm == null ? '----' : rpm.toLocaleString('en-US');
  $('garc').style.strokeDashoffset = String(GAUGE_LEN * (1 - clamp01((rpm || 0) / 14000)));
  $('ign').textContent = fmt(L && L.ign, 1);
  $('tps').innerHTML = (on && L.tps != null ? Math.round(L.tps) : '--') + '<small>%</small>';
  $('tps-b').style.width = (on && L.tps != null ? clamp01(L.tps / 100) * 100 : 0) + '%';
  $('ect').innerHTML = (on && L.ect != null ? Math.round(L.ect) : '--') + '<small>°C</small>';
  $('ect-b').style.width = (on && L.ect != null ? clamp01((L.ect - 40) / 90) * 100 : 0) + '%';
  $('bat').innerHTML = fmt(L && L.bat, 1) + '<small>V</small>';
  $('inj').innerHTML = fmt(L && L.inj, 2) + '<small>ms</small>';
  $('o2').innerHTML = fmt(L && L.o2, 2) + '<small>V O2</small>';
  updateSafety();
}
function clamp01(v) { return Math.max(0, Math.min(1, v)); }
function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }

/* ---------- DTC ---------- */
function renderDtc(r) {
  const list = $('dtc-list');
  list.innerHTML = '';
  const codes = (r && r.codes) || [];
  const active = codes.filter(c => c.active).length;
  $('dtc-count').textContent = String(active);
  $('dtc-count').classList.toggle('hot', active > 0);
  if (!codes.length) {
    list.appendChild(card('ok', 'dtc clean', 'CLEAN', 'grn', 'NO FAULTS', 'ไม่พบรหัสปัญหาในกล่อง ECU'));
  }
  for (const c of codes) {
    const cur = c.active;
    list.appendChild(card(cur ? 'crit' : 'warn', 'dtc ' + (cur ? 'current' : 'stored'),
      cur ? 'CURRENT' : 'STORED', cur ? 'red' : 'amb',
      'MIL ' + String(c.code).padStart(2, '0'), 'คำอธิบายยังไม่มีในตาราง'));
  }
  $('dtc-time').textContent = 'อ่านเมื่อ ' + new Date().toLocaleTimeString('en-GB');
  S.dtcRead = true;
  $('btn-clear').disabled = !(S.connected && S.dtcRead);
}
function card(cls, extra, badgeText, badgeCls, title, desc) {
  const d = document.createElement('div');
  d.className = 'card ' + cls + ' ' + (extra || '');
  d.innerHTML = '<div class="row"><div class="mono" style="font-weight:800;font-size:16px"></div><span class="badge"></span></div><div class="desc"></div>';
  d.querySelector('.mono').textContent = title;
  const b = d.querySelector('.badge'); b.textContent = badgeText; b.classList.add(badgeCls);
  d.querySelector('.desc').textContent = desc;
  return d;
}

/* ---------- flasher ---------- */
function batteryV() {
  return S.connected && S.live && S.live.ecu && S.live.bat != null ? S.live.bat : null;
}
function batterySafe() { const v = batteryV(); return v != null && v >= LOCK_V; }
function jobRunning() { return S.status && S.status.job && S.status.job.state === 'running'; }

function updateSafety() {
  // The box decides which commands are allowed now (status.allowed). No status yet = nothing is allowed.
  const can = (c) => !!(S.status && Array.isArray(S.status.allowed) && S.status.allowed.includes(c));
  const mt = S.status && S.status.mode;
  $('mode-txt').textContent = 'โหมดกล่อง: ' + (mt ? (BOX_MODE_TXT[mt] || mt) : 'ยังไม่ทราบ (ไม่มีสถานะจากกล่อง)');
  const v = batteryV();
  const safe = batterySafe();
  $('safe-card').classList.toggle('lock', !safe);
  $('safe-txt').className = 'big ' + (safe ? 'g' : 'r');
  $('safe-txt').textContent = v == null ? 'NO LIVE DATA' : (safe ? 'SAFE' : 'LOW BATT LOCK');
  $('safe-v').innerHTML = (v == null ? '--' : v.toFixed(1)) + '<small>V</small>';
  const fi = S.fileInfo;
  const busy = jobRunning() || (S.cmdBusy || 0) > 0;
  const ready = !!(fi && fi.sizeOk && fi.valid && S.connected && safe && !busy);
  $('btn-write').disabled = !ready || WRITE_LOCKED || !can('flash_start');
  // Resume writes the ECU too: same lock as WRITE. Shown only when the firmware reports a failed write that can continue.
  const jb = (S.status && S.status.job) || {};
  const canResume = !!jb.resumable && jb.state !== 'running';
  $('btn-resume').classList.toggle('hide', !canResume);
  $('btn-resume').disabled = !canResume || !S.connected || busy || WRITE_LOCKED || !safe || !can('flash_resume');
  const finished = ['done', 'failed', 'aborted'].includes(jb.state);
  $('btn-dismiss').classList.toggle('hide', !finished || canResume);
  $('btn-dismiss').disabled = busy || !can('dismiss');
  $('btn-read-ecu').disabled = !(S.connected && !busy && can('dump_start'));
  $('btn-read').disabled = !(S.connected && !busy && can('dtc_read'));
  $('file').disabled = busy || !can('upload');
  // RECOVERY writes the ECU, so it follows the same WRITE_LOCKED flag. It needs backup_orig.bin on the box.
  const files = (S.status && S.status.files) || {};
  $('btn-recovery').disabled = !(S.connected && !busy && !WRITE_LOCKED && files.backup > 0 && can('flash_start'));
  $('btn-save-dump').disabled = !(files.dump > 0 && !busy && can('download'));
  $('btn-save-upload').disabled = !(S.connected && S.fileLoaded && !busy && can('download'));
  $('btn-clear').disabled = !(S.connected && S.dtcRead && !busy && can('dtc_clear'));
  $('btn-scan').disabled = busy || !!scanTimer || !can('live');
  const fi2 = S.fileInfo;
  $('btn-ck').disabled = !S.fileLoaded || busy || !can('checksum');
  $('btn-ck').textContent = 'CHECK (' + (ckAlgo === 'auto' ? 'AUTO' : 'SUM' + ckAlgo) + ')';
  $('btn-fix').disabled = !(S.fileLoaded && fi2 && fi2.sizeOk && !fi2.valid) || busy || !can('checksum_fix');
}

function renderFile(name, size, info) {
  $('file-name').textContent = name;
  $('file-size').textContent = size.toLocaleString('en-US') + ' bytes';
  const b = $('file-badges');
  b.innerHTML = '';
  const add = (text, cls) => { const s = document.createElement('span'); s.className = 'chip ' + (cls || ''); s.textContent = text; b.appendChild(s); };
  if (info) {
    add(info.sizeKB + ' KB · ' + (info.sizeOk ? 'SIZE SUPPORTED' : 'SIZE NOT SUPPORTED'), info.sizeOk ? 'on' : '');
    add(info.valid ? 'CHECKSUM OK' + (info.algo ? ' · ' + info.algo : '') : 'CHECKSUM FAIL', info.valid ? 'on' : '');
  }
}

function renderJob(job) {
  if (!job) return;
  const pct = job.pct | 0;
  $('pct').textContent = pct + '%';
  $('pbar').style.width = pct + '%';
  $('stage').textContent = job.msg || job.stage || (job.state === 'idle' ? 'พร้อม' : job.state);
  const critical = (job.kind === 'flash' || job.kind === 'recovery') &&
    ['enter', 'erase', 'write', 'verify', 'finish'].includes(job.stage);
  const abortBtn = $('btn-abort');
  abortBtn.classList.toggle('hide', job.state !== 'running');
  abortBtn.disabled = critical || !(S.status && Array.isArray(S.status.allowed) && S.status.allowed.includes('abort'));
  abortBtn.textContent = critical ? 'ยกเลิกไม่ได้ (กำลังเขียน ECU)' : 'ABORT';
  const key = job.kind + ':' + job.state + ':' + job.msg;
  if (key !== S.lastJob && job.state !== 'idle') {
    S.lastJob = key;
    const cls = job.state === 'failed' ? 'e' : (job.state === 'done' ? 's' : (job.state === 'aborted' ? 'w' : ''));
    log(job.kind.toUpperCase() + ' ' + job.state + ' · ' + (job.msg || ''), cls);
    if (S.wantDump && job.kind === 'dump' && job.state !== 'running') {
      S.wantDump = false;
      if (job.state === 'done') downloadFile('dump').catch(() => {});
    }
  }
}

/* ---------- health (sensor check from live data) ----------
 * Pure function: samples = [{rpm,tps,bat,ect,o2,ign,inj}] (null = missing), link = counters at start/end.
 * Thresholds are DRAFT values (see docs/ECU_SPEC_TODO.md) and are not confirmed on a real ECU. */
function evaluateHealth(samples, link) {
  const col = (k) => samples.map(s => s[k]).filter(v => typeof v === 'number' && isFinite(v));
  const range = (a) => a.length ? Math.max(...a) - Math.min(...a) : 0;
  const mean = (a) => a.reduce((x, y) => x + y, 0) / a.length;
  const rpm = col('rpm'), rpmMax = rpm.length ? Math.max(...rpm) : 0, rpmRange = range(rpm);
  const running = rpmMax >= 500;
  const out = [];
  const add = (id, name, st, detail) => out.push({ id, name, st, detail });

  // K-Line link quality: error rate over the scan window
  const dOk = link.ok1 - link.ok0, dErr = link.err1 - link.err0, tot = dOk + dErr;
  if (tot < 5) add('link', 'การเชื่อมต่อ K-Line', 'wait', 'ตอบกลับน้อยเกินไป (' + tot + ') ประเมินไม่ได้');
  else {
    const rate = dErr / tot;
    add('link', 'การเชื่อมต่อ K-Line', rate > 0.3 ? 'bad' : rate > 0.1 ? 'warn' : 'ok',
      'ผิดพลาด ' + Math.round(rate * 100) + '% (' + dErr + '/' + tot + ')');
  }

  if (!rpm.length) add('rpm', 'สัญญาณ RPM', 'bad', 'ไม่มีค่า RPM จาก ECU');
  else add('rpm', 'สัญญาณ RPM', 'ok', 'สูงสุด ' + rpmMax.toLocaleString('en-US') + ' rpm');

  // Battery: thresholds from the draft spec (engine off vs running)
  const bat = col('bat');
  if (!bat.length) add('bat', 'แบตเตอรี่', 'bad', 'ไม่มีค่าแรงดัน');
  else {
    const v = mean(bat).toFixed(1);
    if (!running) {
      const st = mean(bat) < 11.0 ? 'bad' : mean(bat) < 11.8 ? 'warn' : 'ok';
      add('bat', 'แบตเตอรี่ (เครื่องดับ)', st, v + ' V · ' + (st === 'ok' ? 'ปกติ' : st === 'warn' ? 'เริ่มเสื่อม' : 'อ่อนมาก'));
    } else {
      const st = mean(bat) < 13.0 ? 'warn' : mean(bat) > 15.0 ? 'bad' : 'ok';
      add('bat', 'ระบบชาร์จ (เครื่องติด)', st, v + ' V · ' + (st === 'ok' ? 'ปกติ' : st === 'warn' ? 'ชาร์จต่ำ' : 'ชาร์จเกิน'));
    }
  }

  // TPS: the firmware reports % only, so the draft volt limits cannot be applied
  const tps = col('tps');
  if (!tps.length) add('tps', 'ลิ้นเร่ง (TPS)', 'bad', 'ไม่มีค่า TPS');
  else if (tps.some(v => v < 0 || v > 100)) add('tps', 'ลิ้นเร่ง (TPS)', 'bad', 'ค่าเกินช่วง 0–100 %');
  else if (rpmRange < 800) add('tps', 'ลิ้นเร่ง (TPS)', 'wait', 'RPM เปลี่ยนแค่ ' + rpmRange + ' (ต้อง ≥ 800) จึงตรวจการค้างไม่ได้');
  else if (range(tps) < 1) add('tps', 'ลิ้นเร่ง (TPS)', 'warn', 'นิ่งที่ ' + tps[0] + '% ขณะ RPM เปลี่ยน (อาจค้าง)');
  else add('tps', 'ลิ้นเร่ง (TPS)', 'ok', 'ช่วง ' + Math.min(...tps) + '–' + Math.max(...tps) + ' %');

  // ECT: only the extremes are flagged (a warm engine is normally steady)
  const ect = col('ect');
  if (!ect.length) add('ect', 'อุณหภูมิ (ECT)', 'bad', 'ไม่มีค่า ECT');
  else {
    const m = mean(ect);
    if (m <= -39 || m >= 125) add('ect', 'อุณหภูมิ (ECT)', 'bad', m.toFixed(0) + ' °C · ค่าสุดขอบ อาจวงจรขาดหรือลงกราวด์');
    else add('ect', 'อุณหภูมิ (ECT)', 'ok', m.toFixed(0) + ' °C');
  }

  // O2: must swing when warm and running
  const o2 = col('o2');
  if (!o2.length) add('o2', 'O2 sensor', 'bad', 'ไม่มีค่า O2');
  else if (o2.some(v => v < 0 || v > 1.2)) add('o2', 'O2 sensor', 'bad', 'ค่าเกินช่วง 0–1.2 V');
  else if (running && rpmMax >= 1200 && range(o2) < 0.05) add('o2', 'O2 sensor', 'warn', 'ไม่สวิงขณะเครื่องติด (อาจเสีย หรือยังไม่อุ่น)');
  else add('o2', 'O2 sensor', 'ok', 'ช่วง ' + Math.min(...o2).toFixed(2) + '–' + Math.max(...o2).toFixed(2) + ' V');

  // Ignition and injector: presence only
  const ign = col('ign'), inj = col('inj');
  add('ign', 'มุมจุดระเบิด (IGN)', ign.length ? 'ok' : 'warn', ign.length ? 'เฉลี่ย ' + mean(ign).toFixed(1) + '°' : 'ไม่มีค่า');
  add('inj', 'หัวฉีด (INJ)', inj.length ? 'ok' : 'warn', inj.length ? 'เฉลี่ย ' + mean(inj).toFixed(2) + ' ms' : 'ไม่มีค่า');

  // Not sent by the firmware
  add('iat', 'อุณหภูมิอากาศ (IAT)', 'wait', 'เฟิร์มแวร์ยังไม่ส่งค่า');
  add('map', 'ความดันท่อร่วม (MAP)', 'wait', 'เฟิร์มแวร์ยังไม่ส่งค่า');
  return out;
}

const HST = { ok: ['grn', 'OK'], warn: ['amb', 'DEGRADED'], bad: ['red', 'FAULT'], wait: ['cy', 'NO DATA'] };
let scanTimer = null, scanSamples = [], scanLink0 = null, scanStart = 0;

function renderHealth(results) {
  const cnt = { ok: 0, warn: 0, bad: 0, wait: 0 };
  results.forEach(r => cnt[r.st]++);
  $('health-sum').innerHTML = [
    ['ok', 'OK', 'grn'], ['warn', 'DEGRADED', 'amb'], ['bad', 'FAULT', 'red'], ['wait', 'NO DATA', 'cy'],
  ].map(([k, lbl, c]) => '<div style="color:var(--' + c + ')">' + cnt[k] + '<small>' + lbl + '</small></div>').join('');
  const list = $('health-list');
  list.innerHTML = '';
  for (const r of results) {
    const [c, lbl] = HST[r.st];
    const cls = r.st === 'ok' ? 'ok' : r.st === 'warn' ? 'warn' : r.st === 'bad' ? 'crit' : '';
    const d = document.createElement('div');
    d.className = 'card hcard ' + cls;
    d.innerHTML = '<div><div class="nm"></div><div class="det"></div></div><span class="badge"></span>';
    d.querySelector('.nm').textContent = r.name;
    d.querySelector('.det').textContent = r.detail;
    const b = d.querySelector('.badge'); b.textContent = lbl; b.classList.add(c);
    list.appendChild(d);
  }
}

function startHealthScan() {
  if (scanTimer) return;
  if (jobRunning() || (S.cmdBusy || 0) > 0) { log('HEALTH: รองานปัจจุบันให้จบก่อน', 'w'); return; }
  if (!S.connected || !S.live) {
    $('scan-txt').textContent = 'ต้องเชื่อมต่อ ECU ก่อน (แตะสถานะด้านบน)';
    log('HEALTH: ยังไม่ได้เชื่อมต่อ ECU', 'w');
    return;
  }
  scanSamples = [];
  scanLink0 = S.status && S.status.link ? { ok0: S.status.link.ok | 0, err0: S.status.link.err | 0 } : { ok0: 0, err0: 0 };
  scanStart = Date.now();
  $('scan-wrap').classList.remove('hide');
  $('btn-scan').disabled = true;
  log('HEALTH: เริ่มเก็บข้อมูล 10 วินาที', 'w');
  scanTimer = setInterval(() => {
    const el = Date.now() - scanStart;
    $('scan-bar').style.width = Math.min(100, el / 100) + '%';
    $('scan-txt').textContent = 'กำลังเก็บข้อมูล… ' + scanSamples.length + ' ตัวอย่าง';
    if (el >= 10000) finishHealthScan();
  }, 300);
}

async function finishHealthScan() {
  clearInterval(scanTimer); scanTimer = null;
  await pollStatus();
  const l = S.status && S.status.link ? S.status.link : {};
  const link = { ...scanLink0, ok1: l.ok | 0, err1: l.err | 0 };
  const res = evaluateHealth(scanSamples, link);
  renderHealth(res);
  const bad = res.filter(r => r.st === 'bad').length, warn = res.filter(r => r.st === 'warn').length;
  $('scan-txt').textContent = 'เสร็จ · ' + scanSamples.length + ' ตัวอย่าง · FAULT ' + bad + ' · DEGRADED ' + warn;
  $('scan-bar').style.width = '100%';
  $('btn-scan').disabled = false;
  log('HEALTH เสร็จ: FAULT ' + bad + ', DEGRADED ' + warn, bad ? 'e' : warn ? 'w' : 's');
}

/* ---------- checksum (firmware analyze/fix on the UPLOADED copy, never the ECU) ----------
 * Complement scheme: the big-endian word sum of the whole image must be 0 mod 2^16 (SUM16)
 * or 2^32 (SUM32). The check word sits at the end of the file: offset = size - word bytes.
 * Fix recomputes that word in the uploaded file only. */
let ckAlgo = 'auto';
function ckWidth(info) { return (info.algo === 'SUM32' || (info.algo === 'none' && ckAlgo === '32')) ? 4 : 2; }
function hex(v, w) { return v == null ? '--' : '0x' + Number(v).toString(16).toUpperCase().padStart(w, '0'); }

async function runChecksum(mode) {
  const c = await act(mode === 'fix' ? 'FIX' : 'CHECKSUM', () => S.backend.checksum(mode, ckAlgo));
  S.fileInfo = { size: c.size, sizeKB: c.sizeKB, sizeOk: !!c.sizeOk, valid: !!c.valid, valid16: !!c.valid16,
    valid32: !!c.valid32, algo: c.algo || 'none', fixed: !!c.fixed, stored: c.stored };
  renderFile(S.fileName, S.fileSize, S.fileInfo);
  renderChecksum(S.fileInfo);
  const i = S.fileInfo;
  log((mode === 'fix' ? 'FIX ' : 'CHECKSUM ') + (ckAlgo === 'auto' ? 'AUTO' : 'SUM' + ckAlgo) + ' · ' +
    (!i.sizeOk ? 'ขนาดไม่รองรับ' : i.valid ? (i.fixed ? 'แก้แล้ว ผ่าน' : 'ผ่าน ' + i.algo) : 'ไม่ผ่าน'),
    !i.sizeOk ? 'e' : i.valid ? 's' : 'w');
  updateSafety();
  return i;
}

function renderChecksum(info) {
  const badge = $('ck-badge'), note = $('ck-note');
  if (!info) {
    badge.className = 'badge cy'; badge.textContent = 'ยังไม่ตรวจ';
    $('ck-off').textContent = '--'; $('ck-stored').textContent = '--';
    $('ck-v16').textContent = '--'; $('ck-v32').textContent = '--';
    note.textContent = 'เลือกไฟล์ .bin ก่อน';
    return;
  }
  const w = ckWidth(info);
  let cls = 'red', label = 'FAIL';
  if (!info.sizeOk) { cls = 'amb'; label = 'SIZE ?'; }
  else if (info.fixed) { cls = 'cy'; label = 'FIXED'; }
  else if (info.valid) { cls = 'grn'; label = 'OK · ' + info.algo; }
  badge.className = 'badge ' + cls; badge.textContent = label;
  $('ck-off').textContent = info.sizeOk ? hex(info.size - w, 6) : '--';
  $('ck-stored').textContent = info.sizeOk ? hex(info.stored, w * 2) : '--';
  $('ck-v16').textContent = info.sizeOk ? (info.valid16 ? 'PASS' : 'FAIL') : '--';
  $('ck-v32').textContent = info.sizeOk ? (info.valid32 ? 'PASS' : 'FAIL') : '--';
  note.textContent = !info.sizeOk ? 'ขนาดไฟล์ไม่รองรับ จึงตรวจและแก้ไม่ได้'
    : info.fixed ? 'แก้ค่า checksum ในไฟล์ที่อัปโหลดแล้ว และตรวจซ้ำผ่าน (ยังไม่ได้เขียนลง ECU)'
    : info.valid ? 'Checksum ผ่านแล้ว ไม่ต้องแก้'
    : 'Checksum ไม่ผ่าน กด FIX เพื่อคำนวณค่าที่ offset ท้ายไฟล์ใหม่ (แก้เฉพาะไฟล์ที่อัปโหลด)';
}

/* ---------- ECU profile (Android app only) ----------
 * Every new ECM ID seen while connected is recorded automatically (seen counter, size, time),
 * so real connections are never thrown away. The user can name the car; the name is stored with the same row.
 * Matching: same ECM ID + same file size = strongest; same ECM ID only = weaker. checksumOffset is shown when known. */
let profKey = '';
let profLast = null;  // last status seen by profileRender (used by the save button)
let profMatch = null; // last match result (profile row, ecuCode, checksumOffset)
function profBridge(fn, ...args) {
  try { return JSON.parse(window.MotorBoyNative[fn](...args)); } catch (e) { return null; }
}
function profileRender(s) {
  const card = $('prof-card');
  if (!card || card.classList.contains('hide')) return;
  profLast = s;
  const l = s.link || {}, f = s.files || {};
  const ecm = l.id || '';
  const size = f.dump > 0 ? f.dump : (f.upload > 0 ? f.upload : 0);
  $('prof-ecm').textContent = ecm ? ecm.match(/.{1,2}/g).join(' ') : '—';
  $('prof-size').textContent = size ? (size / 1024) + ' KB' : 'ยังไม่มีไฟล์';
  $('btn-prof-save').disabled = !ecm;
  if (!ecm) { $('prof-match').textContent = 'เชื่อมต่อ ECU เพื่อจับคู่โปรไฟล์'; return; }
  const key = ecm + '|' + size;
  if (l.ecu && key !== profKey) {
    profKey = key;
    profBridge('profileLearn', ecm, String(size), '', '', '');
  }
  const m = profBridge('profileMatch', ecm, String(size)) || { confidence: 'none' };
  profMatch = m;
  const p = m.profile;
  const nx = window.MotorBoyNative.dumpNext(ecm);
  $('prof-next').textContent = 'ไฟล์ dump ถัดไป: ' + nx + (nx === 'read0' ? ' (ก่อนซ่อม)' : ' (หลังซ่อม)');
  if (!p) {
    $('prof-match').textContent = 'ยังไม่รู้จักรุ่นนี้ · ระบบเก็บ ECM ID นี้ไว้แล้ว ใส่ชื่อรุ่นแล้วกดบันทึก';
  } else {
    const how = m.confidence === 'size' ? 'ตรงทั้ง ECM และขนาดไฟล์' : 'ตรงเฉพาะ ECM (ขนาดไฟล์ยังไม่ตรง)';
    const off = (p.checksumOffset === null || p.checksumOffset === undefined) ? 'ยังไม่ทราบ' : p.checksumOffset;
    $('prof-match').textContent = how + ' · รุ่น: ' + (p.model || '—') + ' · ปี: ' + (p.year || '—') +
      ' · รหัสกล่อง: ' + (p.ecuCode || '—') + ' · Checksum offset: ' + off + ' · เคยเชื่อมต่อ ' + (p.seen || 0) + ' ครั้ง';
  }
}
function initNativeProfile() {
  $('prof-card').classList.remove('hide');
  $('btn-prof-save').addEventListener('click', () => {
    const ecm = (profLast && profLast.link && profLast.link.id) || '';
    if (!ecm) return;
    const f = (profLast && profLast.files) || {};
    const size = f.dump > 0 ? f.dump : (f.upload > 0 ? f.upload : 0);
    const r = profBridge('profileLearn', ecm, String(size), $('prof-model').value, $('prof-year').value, $('prof-code').value);
    $('prof-msg').textContent = (r && !r.error) ? 'บันทึกแล้ว · เคยเชื่อมต่อ ' + (r.seen || 0) + ' ครั้ง' : 'บันทึกไม่สำเร็จ ' + ((r && r.error) || '');
    profKey = '';  // re-match on the next poll
  });
  $('btn-prof-reset').addEventListener('click', () => {
    const ecm = (profLast && profLast.link && profLast.link.id) || '';
    if (!ecm) return;
    window.MotorBoyNative.dumpReset(ecm);
    $('prof-msg').textContent = 'เริ่มรอบใหม่แล้ว ไฟล์ถัดไปเป็น read0';
    profKey = '';
  });
  $('btn-prof-export').addEventListener('click', () => {
    const where = window.MotorBoyNative.profileExport();
    $('prof-msg').textContent = where && !where.startsWith('error') ? 'ส่งออกแล้ว: ' + where : 'ส่งออกไม่สำเร็จ ' + where;
  });
}

/* ---------- OTA (Android app only; the APK provides window.MotorBoyNative) ----------
 * The APK calls window.MOTORBOY.PROJECT.GARAGE.nativeEvent('ota', json) for progress. */
let otaTimer = null;
function otaInfo() {
  try { return JSON.parse(window.MotorBoyNative.otaInfo()); } catch (e) { return null; }
}
/* Version picker: the server keeps the newest 5 releases; any of them can be installed.
 * Installing an older one is a downgrade and may not match settings written by a newer build. */
function otaVersionChanged() {
  const sel = $('ota-ver');
  const v = sel.value;
  const cur = otaInfo() ? otaInfo().version : '';
  const older = !!v && !!cur && v !== cur && otaIsOlder(v, cur);
  $('ota-warn').textContent = older ? 'ย้อนกลับเป็น ' + v + ' (เวอร์ชันเก่ากว่าที่ติดตั้งอยู่) การตั้งค่าที่เขียนด้วยเวอร์ชันใหม่อาจใช้ไม่ได้' : '';
  $('btn-ota-get').disabled = !v || S.otaRunning || jobRunning();
}
function otaIsOlder(a, b) {
  const x = (a.match(/\d+/g) || []).map(Number), y = (b.match(/\d+/g) || []).map(Number);
  for (let i = 0; i < Math.max(x.length, y.length); i++) {
    const d = (x[i] || 0) - (y[i] || 0);
    if (d) return d < 0;
  }
  return false;
}
function otaRender(i) {
  if (!i) return;
  const parts = [];
  if (!i.enabled) parts.push('ยังไม่ได้ตั้งค่า URL อัปเดต (MB_OTA_URL)');
  else if (i.version) parts.push('เวอร์ชันที่ติดตั้ง: ' + i.version);
  if (i.updateAvailable) parts.push('มีเวอร์ชันใหม่: ' + i.latest);
  if (i.fwReady) parts.push('Firmware พร้อม');
  if (i.fsReady) parts.push('UI พร้อม');
  $('ota-note').textContent = parts.join(' · ') || 'ยังไม่มีไฟล์อัปเดต';
  $('btn-ota-check').disabled = !i.enabled || S.otaRunning;
  // rebuild the version list only when it changes, so the user's selection is kept
  const sel = $('ota-ver');
  const list = (i.versions || []).join('|');
  if (sel.dataset.list !== list) {
    sel.dataset.list = list;
    sel.innerHTML = '';
    (i.versions || []).forEach(v => {
      const o = document.createElement('option');
      o.value = v;
      o.textContent = v + (v === i.version ? ' (ติดตั้งอยู่)' : v === i.latest ? ' (ล่าสุด)' : '');
      sel.appendChild(o);
    });
    if (i.version && (i.versions || []).includes(i.version)) sel.value = i.version;
    otaVersionChanged();
  }
  $('btn-ota-push').disabled = !(i.fwReady || i.fsReady) || S.otaRunning || jobRunning();
}
function onOtaEvent(e) {
  if (!e) return;
  if (e.phase === 'error' || e.phase === 'done') {
    S.otaRunning = false;
    $('ota-prog').textContent = (e.phase === 'done' ? 'เสร็จ · ' : 'ผิดพลาด · ') + (e.msg || '');
    log('OTA ' + e.phase + ' · ' + (e.msg || ''), e.phase === 'done' ? 's' : 'e');
    vibrate(e.phase === 'done' ? '60' : '200,100,200');
  } else {
    S.otaRunning = true;
    $('ota-prog').textContent = (e.msg || e.phase) + (e.pct != null ? ' · ' + e.pct + '%' : '');
  }
  otaRender(otaInfo());
}
function initNativeOta() {
  $('ota-card').classList.remove('hide');
  otaRender(otaInfo());
  $('btn-ota-check').addEventListener('click', () => {
    log('OTA: ตรวจไฟล์อัปเดต', 'w'); window.MotorBoyNative.otaCheck(); otaRender(otaInfo());
  });
  $('ota-ver').addEventListener('change', otaVersionChanged);
  $('btn-ota-get').addEventListener('click', () => {
    const v = $('ota-ver').value;
    if (!v) return;
    const cur = (otaInfo() || {}).version || '';
    const msg = otaIsOlder(v, cur)
      ? 'ย้อนกลับไป ' + v + '? (เวอร์ชันเก่ากว่าที่ติดตั้งอยู่)'
      : 'ดาวน์โหลดเวอร์ชัน ' + v + '?';
    if (!confirm(msg)) return;
    S.otaRunning = true; log('OTA: ดาวน์โหลด ' + v, 'w');
    window.MotorBoyNative.otaCheckVersion(v); otaRender(otaInfo());
  });
  $('btn-ota-push').addEventListener('click', () => {
    if (!confirm('ส่งอัปเดตเข้า ECU ตอนนี้? ห้ามปิดสวิตช์กุญแจระหว่างอัปเดต')) return;
    S.otaRunning = true; log('OTA: ส่งอัปเดตเข้า ECU', 'w'); window.MotorBoyNative.otaPush(); otaRender(otaInfo());
  });
  // refresh the OTA card state every few seconds (files can arrive while the page is open)
  otaTimer = setInterval(() => otaRender(otaInfo()), 4000);
}
window.MOTORBOY = window.MOTORBOY || {};
window.MOTORBOY.PROJECT = window.MOTORBOY.PROJECT || {};
window.MOTORBOY.PROJECT.GARAGE = window.MOTORBOY.PROJECT.GARAGE || {};
window.MOTORBOY.PROJECT.GARAGE.nativeEvent = function (type, payload) {
  let p = payload;
  if (typeof p === 'string') { try { p = JSON.parse(p); } catch (e) { p = { msg: p }; } }
  if (type === 'ota') onOtaEvent(p);
};

/* ---------- actions ---------- */
// Every command goes through act(). The command buttons lock as soon as it is sent (cmdBusy),
// not one second later when the status poll sees the job, so a double tap cannot send a second command.
async function act(label, fn) {
  S.cmdBusy = (S.cmdBusy || 0) + 1; updateSafety();
  try {
    const r = await fn();
    if (r && r.ok === false) throw new Error(r.error || 'failed');
    return r;
  } catch (e) {
    log(label + ' ล้มเหลว: ' + e.message, 'e');
    throw e;
  } finally {
    S.cmdBusy = Math.max(0, (S.cmdBusy || 1) - 1); updateSafety();
  }
}

async function connectEcu() {
  try {
    await act('CONNECT', () => S.backend.connect());
    await act('LIVE', () => S.backend.liveMode(true));
    log('เชื่อมต่อ ECU แล้ว', 's');
  } catch (e) {}
}

// Dump file name rule (profiles/README.md): read0_<ECU>_<ECM ID>_<CS offset>.bin, read0 first, then read1.
function dumpFileName() {
  const ecm = (profLast && profLast.link && profLast.link.id) || '';
  if (!ecm || !window.MotorBoyNative || typeof MotorBoyNative.dumpName !== 'function') return '';
  const code = $('prof-code').value || (profMatch && profMatch.profile && profMatch.profile.ecuCode) || '';
  const off = profMatch && profMatch.profile ? profMatch.profile.checksumOffset : null;
  return MotorBoyNative.dumpName(ecm, code, off === null || off === undefined ? '' : String(off)) || '';
}

async function downloadFile(which) {
  const path = S.backend.downloadPath(which);
  let name = 'motorboy_' + which + '.bin';
  if (which === 'dump') name = dumpFileName() || name;
  if (window.MotorBoyNative && typeof MotorBoyNative.download === 'function' && !S.demo) {
    MotorBoyNative.download(path, name);
    log('ส่งคำสั่งบันทึก ' + name + ' ไปยังแอป', 's');
    return;
  }
  if (S.demo) { log('DEMO: ไม่มีไฟล์จริงให้ดาวน์โหลด', 'w'); return; }
  const r = await fetch(path, { headers: S.backend === DEMO ? {} : ECU_ADAPTER.headers() });
  if (!r.ok) throw new Error('HTTP ' + r.status);
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement('a'); a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
  log('ดาวน์โหลด ' + name + ' แล้ว', 's');
}

/* ---------- loops ---------- */
async function pollStatus() {
  try {
    const s = await S.backend.status();
    S.netFail = 0;
    S.status = s;
    S.connected = !!(s.link && s.link.ecu);
    $('ecu-id').textContent = (s.link && s.link.id) ? s.link.id.match(/.{1,2}/g).join(' ') : '—';
    if (!S.demo) {
      setPill(S.connected ? 'on' : 'wait', S.connected ? 'ECU ONLINE' : 'ECU OFFLINE · แตะเพื่อเชื่อม');
    }
    renderJob(s.job);
    updateSafety();
    profileRender(s);
  } catch (e) {
    if (e.status === 401 || e.status === 403) {
      setPill('off', 'TOKEN ไม่ถูกต้อง');
      return;
    }
    // A static preview (e.g. `python3 -m http.server`) has no /api/status. Show that plainly;
    // demo data is only used when asked for explicitly (?demo=1) or from file://.
    if (e.status === 404) { setPill('off', 'ไม่พบ API ของเฟิร์มแวร์ (404)'); return; }
    // fetch() network failures are TypeErrors; check by name so it works across realms too
    if ((e instanceof TypeError || (e && e.name === 'TypeError')) && !S.demo) {
      S.netFail++;
      setPill('wait', 'NO LINK (' + S.netFail + ')');
      if (S.netFail >= 3) setPill('off', 'ไม่ตอบสนอง · ตรวจการเชื่อมต่อกับ ESP8266');
    }
  }
}

async function pollLive() {
  if (!S.connected && !S.demo) return;
  try {
    const raw = await S.backend.live(S.seq);
    S.seq = raw.seq || S.seq;
    S.live = normalizeLive(raw);
    S.live.ecu = !!raw.ecu;
    renderLive();
    if (scanTimer && S.connected) scanSamples.push({ ...S.live });
  } catch (e) { /* keep last values; status loop reports link state */ }
}

function startDemoMode() {
  if (S.demo) return;
  S.demo = true;
  S.backend = DEMO;
  S.netFail = 0;
  setPill('demo', 'DEMO · ข้อมูลจำลอง');
  log('เข้าสู่โหมด DEMO (ไม่มี ECU จริง)', 'w');
}

/* ---------- wiring ---------- */
function setView(v) {
  S.view = v;
  ['tele', 'dtc', 'flash', 'health'].forEach(k => $('v-' + k).classList.toggle('hide', k !== v));
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('act', t.dataset.v === v));
  window.scrollTo({ top: 0 });
}

function vibrate(p) {
  if (window.MotorBoyNative && typeof MotorBoyNative.vibrate === 'function') MotorBoyNative.vibrate(p);
  else if (navigator.vibrate) navigator.vibrate(p.split(',').map(Number));
}

function init() {
  const tok = ECU_ADAPTER.init();
  const hasNative = !!(window.MotorBoyNative);
  log('MotorBoy DocTor S.1 · K-Line ECU · ' + (hasNative ? 'เปิดในแอป' : 'เปิดในเบราว์เซอร์'));

  if (location.protocol === 'file:' || new URLSearchParams(location.search).get('demo') === '1') { startDemoMode(); }
  if (window.MotorBoyNative) { initNativeOta(); initNativeProfile(); }
  else if (!tok && !hasNative) log('ไม่พบ token: หน้านี้ใช้ได้เฉพาะในแอป MotorBoy', 'w');

  document.querySelectorAll('.tab').forEach(t => t.addEventListener('click', () => setView(t.dataset.v)));
  $('pill').addEventListener('click', () => {
    const canConnect = !!(S.status && Array.isArray(S.status.allowed) && S.status.allowed.includes('connect'));
    if (!S.connected && canConnect && !jobRunning() && !(S.cmdBusy > 0)) connectEcu();
  });

  $('btn-read').addEventListener('click', async () => {
    try { renderDtc(await act('READ DTC', () => S.backend.readDtc())); } catch (e) {}
  });
  $('btn-clear').addEventListener('click', async () => {
    if (!confirm('ยืนยันลบโค้ดปัญหาทั้งหมด?')) return;
    try {
      await act('CLEAR DTC', () => S.backend.clearDtc());
      vibrate('60,80,60');
      log('ลบ DTC แล้ว', 's');
      renderDtc(await act('READ DTC', () => S.backend.readDtc()));
    } catch (e) {}
  });

  const pick = async (f) => {
    if (!f) return;
    if (!/\.bin$/i.test(f.name)) { log('ไฟล์ต้องเป็น .bin', 'e'); return; }
    try {
      S.fileName = f.name; S.fileSize = f.size; S.fileLoaded = false; S.fileInfo = null;
      renderFile(f.name, f.size, null);
      renderChecksum(null);
      log('อัปโหลด ' + f.name + ' (' + f.size + ' bytes)');
      await act('UPLOAD', () => S.backend.upload(f));
      S.fileLoaded = true;
      await runChecksum('analyze');
    } catch (e) { S.fileLoaded = false; S.fileInfo = null; renderChecksum(null); updateSafety(); }
  };
  $('file').addEventListener('change', (e) => pick(e.target.files[0]));
  document.querySelectorAll('.seg-b').forEach(b => b.addEventListener('click', async () => {
    ckAlgo = b.dataset.algo;
    document.querySelectorAll('.seg-b').forEach(x => x.classList.toggle('act', x === b));
    if (S.fileLoaded) { try { await runChecksum('analyze'); } catch (e) {} }
    else updateSafety();
  }));
  $('btn-ck').addEventListener('click', async () => { try { await runChecksum('analyze'); } catch (e) {} });
  $('btn-fix').addEventListener('click', async () => {
    if (!confirm('FIX จะแก้ค่า checksum ในไฟล์ .bin ที่อัปโหลดบนอุปกรณ์ (ไม่ได้เขียนลง ECU) ยืนยัน?')) return;
    try { await runChecksum('fix'); } catch (e) {}
  });
  const drop = $('drop');
  ['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', (e) => pick(e.dataTransfer.files[0]));

  $('btn-write').addEventListener('click', async () => {
    if (WRITE_LOCKED) { log('การเขียน ECU ถูกล็อกไว้ (ยังไม่ทดสอบบนโต๊ะ)', 'w'); return; }
    if (!confirm('ห้ามปิดสวิตช์กุญแจระหว่างแฟลช! ยืนยันเขียนไฟล์ลง ECU?')) return;
    try {
      await act('WRITE', () => S.backend.startFlash(false));
      log('เริ่มเขียน ECU (ห้ามปิดสวิตช์กุญแจ)', 'w');
      pollStatus();  // show the new job now, not on the next 1 s tick
    } catch (e) {}
  });
  $('btn-read-ecu').addEventListener('click', async () => {
    try {
      await act('READ', () => S.backend.startDump());
      S.wantDump = true;
      log('เริ่มดูดไฟล์ ECU', 'w');
      pollStatus();
    } catch (e) {}
  });
  $('btn-save-upload').addEventListener('click', async () => {
    try { await downloadFile('upload'); } catch (e) { log('บันทึกไฟล์ล้มเหลว: ' + e.message, 'e'); }
  });
  $('btn-save-dump').addEventListener('click', async () => {
    try { await downloadFile('dump'); } catch (e) { log('บันทึกไฟล์ dump ล้มเหลว: ' + e.message, 'e'); }
  });
  $('btn-recovery').addEventListener('click', async () => {
    if (WRITE_LOCKED) { log('กู้ชีพกล่องถูกล็อก (การเขียน ECU ยังไม่ได้ทดสอบบนโต๊ะ)', 'w'); return; }
    if (!confirm('เริ่มกู้ชีพกล่อง (Safe-Speed)? ห้ามปิดสวิตช์กุญแจระหว่างทำงาน')) return;
    try {
      await act('RECOVERY', () => S.backend.startFlash(true));
      log('เริ่มกู้ชีพกล่อง (Safe-Speed)', 'w');
      pollStatus();
    } catch (e) {}
  });
  $('btn-resume').addEventListener('click', async () => {
    if (WRITE_LOCKED) { log('การทำต่อถูกล็อก (การเขียน ECU ยังไม่ได้ทดสอบบนโต๊ะ)', 'w'); return; }
    if (!confirm('ทำต่อจากจุดที่เขียนล้ม? ห้ามปิดสวิตช์กุญแจระหว่างทำงาน (ไม่ลบ ECU ใหม่)')) return;
    try {
      await act('RESUME', () => S.backend.resume());
      log('ทำต่อจากจุดที่เขียนล้ม (ห้ามปิดสวิตช์กุญแจ)', 'w');
      pollStatus();
    } catch (e) {}
  });
  $('btn-dismiss').addEventListener('click', async () => {
    try { await act('DISMISS', () => S.backend.dismiss()); pollStatus(); } catch (e) {}
  });
  $('btn-scan').addEventListener('click', startHealthScan);
  $('btn-abort').addEventListener('click', async () => {
    if (!confirm('ยกเลิกงานที่กำลังทำอยู่? (ถ้า ECU อยู่ในโหมดแฟลชอาจต้องปิด-เปิดกุญแจใหม่)')) return;
    try { await act('ABORT', () => S.backend.abort()); pollStatus(); } catch (e) {}
  });

  setInterval(pollStatus, 1000);
  setInterval(pollLive, 300);
  pollStatus();
  updateSafety();
  renderLive();
}

document.addEventListener('DOMContentLoaded', init);
</script>
</body>
</html>
''',
    'ESP8266_Firmware/include/box_mode.h': r'''#pragma once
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
''',
    'ESP8266_Firmware/include/checksum.h': r'''// Flash image size detection + checksum verification / repair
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
''',
    'ESP8266_Firmware/include/config.h': r'''// MotorBoy ECU Ecosystem - central firmware configuration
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
''',
    'ESP8266_Firmware/include/ecu_flash.h': r'''// Cooperative Flash job engine: dump / write / recovery.
// step() performs ONE block per call so the web server stays responsive.
#pragma once
#include <Arduino.h>
#include <LittleFS.h>
#include "config.h"
#include "kline.h"
#include "checksum.h"

enum class JobKind : uint8_t { None, Dump, Flash, Recovery };
enum class JobState : uint8_t { Idle, Running, Done, Failed, Aborted };
enum class Phase : uint8_t { Info, Backup, Enter, Erase, Write, Verify, Finish, End };

class FlashJob {
 public:
  JobKind kind = JobKind::None;
  JobState state = JobState::Idle;
  Phase phase = Phase::End;
  uint32_t total = 0;
  uint32_t done = 0;
  char msg[160] = "";
  char stage[10] = "";

  explicit FlashJob(KLine& k) : k_(k) {}

  bool busy() const { return state == JobState::Running; }
  // Box-mode inputs (see include/box_mode.h and docs/BOX_MODES.md).
  // readingPhase: only reads the ECU (dump, or flash Info/Backup). The ECU is not in flash mode yet.
  bool readingPhase() const { return busy() && (kind == JobKind::Dump || phase == Phase::Info || phase == Phase::Backup); }
  // erased: the ECU flash was (or may have been) erased in this write attempt. Set just before the erase request.
  bool erased() const { return erased_; }
  uint8_t pct() const { return total ? (uint8_t)(((uint64_t)done * 100ULL) / total) : 0; }
  // Refused (returns false) once the ECU may be in flash mode; the guard lives here, not only in the HTTP handler.
  bool abort() { if (!busy() || criticalPhase()) return false; abortReq_ = true; return true; }
  // From entering the flash session to the end of verify, an abort would leave the ECU in flash mode
  // or with a half-written image. The request is refused in these phases (the job runs to its end or fails).
  bool criticalPhase() const {
    return phase == Phase::Enter || phase == Phase::Erase || phase == Phase::Write ||
           phase == Phase::Verify || phase == Phase::Finish;
  }

  const char* kindName() const {
    switch (kind) {
      case JobKind::Dump: return "dump";
      case JobKind::Flash: return "flash";
      case JobKind::Recovery: return "recovery";
      default: return "none";
    }
  }
  const char* stateName() const {
    switch (state) {
      case JobState::Running: return "running";
      case JobState::Done: return "done";
      case JobState::Failed: return "failed";
      case JobState::Aborted: return "aborted";
      default: return "idle";
    }
  }

  bool startDump(String& err) {
    if (busy()) { err = "งานอื่นกำลังทำงาน"; return false; }
    resumable_ = false;
    reset(JobKind::Dump, false);
    outPath_ = cfg::F_DUMP;
    setStage("info");
    setMsg("ตรวจขนาดแฟลช ECU");
    phase = Phase::Info;
    state = JobState::Running;
    return true;
  }

  // A write that failed mid-way (after the erase) can continue from the failed block.
  bool resumable() const { return resumable_; }
  uint32_t resumeAt() const { return resumeAt_; }

  // CRC32 + size of a LittleFS file (used to tie a resume to the exact image that failed).
  static bool fileCrc(const char* path, uint32_t& crcOut, uint32_t& sizeOut) {
    File f = LittleFS.open(path, "r");
    if (!f) return false;
    uint32_t c = 0xFFFFFFFFUL, n = 0;
    uint8_t buf[128];
    while (f.available()) {
      size_t k = f.read(buf, sizeof(buf));
      for (size_t i = 0; i < k; i++) {
        c ^= buf[i];
        for (int b = 0; b < 8; b++) c = (c >> 1) ^ (0xEDB88320UL & (0UL - (c & 1UL)));
      }
      n += k;
      yield();
    }
    f.close();
    crcOut = ~c;
    sizeOut = n;
    return true;
  }

  // Continue the failed write: re-enter the flash session, skip the erase, write from resumeAt_,
  // then the normal full read-back verify. Verify is what proves the ECU image is correct.
  bool startResume(String& err) {
    if (busy()) { err = "งานอื่นกำลังทำงาน"; return false; }
    if (!resumable_) { err = "ไม่มีงานเขียนที่ล้มกลางทางให้ทำต่อ"; return false; }
    ck::Report r;
    uint32_t crc = 0, sz0 = 0;
    if (!fileCrc(cfg::F_UPLOAD, crc, sz0) || sz0 != resumeSize_ || crc != resumeCrc_) {
      err = "ไฟล์ภาพไม่ใช่ไฟล์เดิมของงานที่ล้ม ใช้ WRITE ใหม่";
      return false;
    }
    if (!ck::analyze(cfg::F_UPLOAD, r) || !r.exists || !r.sizeOk || !r.valid) { err = "Checksum ไม่ผ่าน ทำต่อไม่ได้"; return false; }
    uint32_t sz = resumeSize_, at = resumeAt_;
    reset(JobKind::Flash, false);
    imgPath_ = cfg::F_UPLOAD;
    imgSize_ = sz;
    total = sz;
    done = at;
    resuming_ = true;
    erased_ = true;  // the earlier attempt already erased the flash
    setStage("enter");
    setMsg("ทำต่อจากจุดที่ล้ม: เข้าโหมดแฟลชใหม่");
    phase = Phase::Enter;
    state = JobState::Running;
    return true;
  }

  // Clears a finished job from the status (Done/Failed/Aborted -> Idle). Never touches the ECU.
  bool dismiss(String& err) {
    if (busy()) { err = "งานกำลังทำงาน"; return false; }
    if (state == JobState::Done || state == JobState::Failed || state == JobState::Aborted) {
      state = JobState::Idle;
      setMsg("");
      setStage("");
    }
    return true;
  }

  bool startFlash(bool recovery, String& err) {
    if (busy()) { err = "งานอื่นกำลังทำงาน"; return false; }
    const char* path = recovery ? cfg::F_BACKUP : cfg::F_UPLOAD;
    ck::Report r;
    if (!ck::analyze(path, r) || !r.exists) { err = recovery ? "ไม่พบ /backup_orig.bin" : "ยังไม่ได้เลือกไฟล์"; return false; }
    if (!r.sizeOk) { err = "ขนาดไฟล์ไม่รองรับ (32–384KB)"; return false; }
    if (!r.valid) { err = "Checksum ไม่ผ่าน กรุณาตรวจเช็ก/ซ่อมก่อน"; return false; }
    // Only a start that passed every check may drop the resume state (a refused start must not lose it).
    resumable_ = false;
    reset(recovery ? JobKind::Recovery : JobKind::Flash, recovery);
    imgPath_ = path;
    imgSize_ = r.size;
    total = r.size;
    setStage("info");
    setMsg(recovery ? "Recovery: ตรวจ ECU" : "ตรวจขนาดแฟลช ECU");
    phase = Phase::Info;
    state = JobState::Running;
    return true;
  }

  void step() {
    if (!busy()) return;
    k_.idleHook = hook;
    k_.byteGapUs = recovery_ ? cfg::SAFE_GAP_US : 0;
    if (abortReq_) { finishAbort(); k_.idleHook = nullptr; k_.byteGapUs = 0; return; }
    switch (phase) {
      case Phase::Info: doInfo(); break;
      case Phase::Backup: doRead(); break;
      case Phase::Enter: doEnter(); break;
      case Phase::Erase: doErase(); break;
      case Phase::Write: doWrite(); break;
      case Phase::Verify: doVerify(); break;
      case Phase::Finish: doFinish(); break;
      default: break;
    }
    k_.idleHook = nullptr;
    k_.byteGapUs = 0;
  }

  static void (*hook)();
  // Battery gate: returns true while the car battery is above BAT_CRIT_V.
  // Installed by main.cpp; checked before erase and periodically during write (H2).
  static bool (*batteryHook)();

 private:
  KLine& k_;
  bool abortReq_ = false;
  bool recovery_ = false;
  bool resumable_ = false;  // last flash write failed after the erase; can continue from resumeAt_
  bool resuming_ = false;   // this attempt continues an earlier write (no erase)
  bool erased_ = false;     // the ECU flash was erased in this write attempt
  uint32_t resumeAt_ = 0;
  uint32_t resumeSize_ = 0;
  uint32_t resumeCrc_ = 0;  // CRC32 of the image that failed; resume must continue that exact image
  const char* outPath_ = cfg::F_DUMP;
  const char* imgPath_ = cfg::F_UPLOAD;
  uint32_t imgSize_ = 0;
  uint32_t flashSize_ = 0;
  uint16_t blk_ = cfg::NORMAL_BLOCK;
  uint8_t retries_ = cfg::NORMAL_RETRY;
  File file_;

  void reset(JobKind k, bool rec) {
    if (file_) file_.close();
    kind = k;
    recovery_ = rec;
    abortReq_ = false;
    resuming_ = false;
    erased_ = false;
    total = done = 0;
    flashSize_ = imgSize_ = 0;
    blk_ = rec ? cfg::SAFE_BLOCK : cfg::NORMAL_BLOCK;
    retries_ = rec ? cfg::SAFE_RETRY : cfg::NORMAL_RETRY;
    msg[0] = 0;
  }
  void setMsg(const char* m) { strlcpy(msg, m, sizeof(msg)); }
  void setStage(const char* s) { strlcpy(stage, s, sizeof(stage)); }
  void fail(const char* m) {
    if (file_) file_.close();
    if (phase == Phase::Write && kind == JobKind::Flash && !recovery_) {
      resumeAt_ = done;  // done only moves after an acknowledged block, so this is the first unwritten block
      resumeSize_ = imgSize_;
      uint32_t sz = 0;
      resumable_ = fileCrc(imgPath_, resumeCrc_, sz) && sz == imgSize_;
    }
    setMsg(m);
    state = JobState::Failed;
    phase = Phase::End;
  }
  void finishAbort() {
    if (file_) file_.close();
    state = JobState::Aborted;
    bool danger = (phase == Phase::Erase || phase == Phase::Write);
    setMsg(danger ? "ยกเลิกกลางการเขียน! ใช้ Recovery ทันที" : "ยกเลิกแล้ว");
    phase = Phase::End;
  }

  template <size_t N>
  bool tx(uint8_t cmd, const uint8_t* d, size_t n, uint8_t (&out)[N], size_t& len, uint32_t to = cfg::RESP_TIMEOUT_MS * 2) {
    for (uint8_t i = 0; i <= retries_; i++) {
      if (k_.request(cmd, d, n, out, len, to)) return true;
      uint32_t t0 = millis();
      while (millis() - t0 < 25) { yield(); }
    }
    return false;
  }

  void doInfo() {
    uint8_t out[32];
    size_t n = 0;
    const uint8_t d[1] = {cfg::SUB_INFO};
    if (tx(cfg::CMD_FLASH_SESSION, d, 1, out, n) && n >= 4 && out[0] == cfg::CMD_FLASH_SESSION && out[1] == cfg::SUB_INFO) {
      flashSize_ = (((uint32_t)out[2] << 8) | out[3]) * 1024UL;
    }
    if (kind == JobKind::Dump) {
      if (!ck::sizeSupported(flashSize_)) return fail("ECU ไม่ตอบขนาดแฟลช (ตรวจสายและ Kernel)");
      total = flashSize_;
      return startRead(cfg::F_DUMP, "dump", "กำลังดูดไฟล์ Flash");
    }
    // H1: never erase unless the ECU has confirmed its flash size AND it matches the image.
    // A silent ECU (flashSize_ == 0) must not fall through to erase/write.
    if (!flashSize_) return fail("ECU ไม่ตอบขนาดแฟลช ยกเลิกเพื่อความปลอดภัย (ยังไม่ได้ลบ)");
    if (flashSize_ != imgSize_) {
      char b[160];
      snprintf(b, sizeof(b), "ไฟล์ %luKB ไม่ตรงกับ ECU %luKB (ยังไม่ได้ลบ)", (unsigned long)(imgSize_ / 1024), (unsigned long)(flashSize_ / 1024));
      return fail(b);
    }
    if (!recovery_ && !LittleFS.exists(cfg::F_BACKUP)) {
      total = flashSize_;
      return startRead(cfg::F_BACKUP, "backup", "สำรองไฟล์เดิม /backup_orig.bin");
    }
    beginEnter();
  }

  void startRead(const char* path, const char* st, const char* m) {
    file_ = LittleFS.open(path, "w");
    if (!file_) return fail("เปิดไฟล์ปลายทางไม่ได้ (พื้นที่เต็ม?)");
    outPath_ = path;
    done = 0;
    setStage(st);
    setMsg(m);
    phase = Phase::Backup;
  }

  void doRead() {
    uint32_t n = total - done;
    if (n > blk_) n = blk_;
    uint8_t d[4] = {(uint8_t)(done >> 16), (uint8_t)(done >> 8), (uint8_t)done, (uint8_t)n};
    uint8_t out[250];
    size_t len = 0;
    if (!tx(cfg::CMD_READ_BLOCK, d, 4, out, len) || len != n + 1 || out[0] != cfg::CMD_READ_BLOCK) {
      char b[80];
      snprintf(b, sizeof(b), "อ่านล้มเหลวที่ 0x%06lX", (unsigned long)done);
      return fail(b);
    }
    if ((uint32_t)file_.write(out + 1, n) != n) return fail("เขียนไฟล์ไม่สำเร็จ (พื้นที่เต็ม?)");
    done += n;
    if (done < total) return;
    file_.close();
    if (kind == JobKind::Dump) {
      if (!LittleFS.exists(cfg::F_BACKUP)) copyFile(cfg::F_DUMP, cfg::F_BACKUP);
      setMsg("ดูดไฟล์สำเร็จ");
      state = JobState::Done;
      phase = Phase::End;
      return;
    }
    beginEnter();
  }

  void copyFile(const char* from, const char* to) {
    File a = LittleFS.open(from, "r");
    File b = LittleFS.open(to, "w");
    if (!a || !b) { if (a) a.close(); if (b) b.close(); return; }
    uint8_t buf[256];
    while (a.available()) {
      size_t n = a.read(buf, sizeof(buf));
      if (!n) break;
      b.write(buf, n);
      yield();
    }
    a.close();
    b.close();
  }

  void beginEnter() {
    total = imgSize_;
    done = 0;
    setStage("enter");
    setMsg("เข้าโหมดแฟลช");
    phase = Phase::Enter;
  }

  void doEnter() {
    uint8_t out[16];
    size_t n = 0;
    const uint8_t d[1] = {cfg::SUB_ENTER};
    if (!tx(cfg::CMD_FLASH_SESSION, d, 1, out, n) || n < 2 || out[1] != cfg::SUB_ENTER)
      return fail(resuming_ ? "ทำต่อไม่ได้: ECU ไม่ยอมเข้าโหมดแฟลช (ปิด-เปิดกุญแจ แล้วลองใหม่)" : "ECU ไม่ยอมเข้าโหมดแฟลช");
    if (resuming_) {
      // Erase from the first attempt still holds (flash is non-volatile). Write on from the failed block.
      if (batteryHook && !batteryHook()) return fail("แบตเตอรี่ต่ำ ยังไม่ได้ทำต่อ (ยังไม่ได้เขียนเพิ่ม)");
      imgFile();
      if (!file_) return fail("เปิดไฟล์ภาพแฟลชไม่ได้");
      done = resumeAt_;
      setStage("write");
      setMsg("ทำต่อจากจุดที่ล้ม");
      phase = Phase::Write;
      return;
    }
    setStage("erase");
    setMsg("กำลังลบแฟลช (รอสักครู่ ห้ามถอดไฟ)");
    phase = Phase::Erase;
  }

  void doErase() {
    // H2: re-check the battery with a fresh reading right before the point of no return.
    if (batteryHook && !batteryHook()) return fail("แบตเตอรี่ต่ำ/ไม่มีข้อมูล ยกเลิกก่อนลบ (ยังไม่ได้ลบ)");
    uint8_t out[16];
    size_t n = 0;
    const uint8_t d[1] = {cfg::SUB_ERASE};
    erased_ = true;  // from here on the ECU may be blank, even if the request fails
    if (!k_.request(cfg::CMD_FLASH_SESSION, d, 1, out, n, cfg::ERASE_TIMEOUT_MS) || n < 2 || out[1] != cfg::SUB_ERASE)
      return fail("ลบแฟลชล้มเหลว! ใช้ Recovery ทันที");
    imgFile();
    if (!file_) return fail("เปิดไฟล์ภาพแฟลชไม่ได้");
    done = 0;
    setStage("write");
    setMsg(recovery_ ? "Recovery: เขียนบล็อก 64 ไบต์ (Safe-Speed)" : "กำลังแฟลชลงกล่อง");
    phase = Phase::Write;
  }

  void imgFile() { file_ = LittleFS.open(imgPath_, "r"); }

  void doWrite() {
    uint32_t n = total - done;
    if (n > blk_) n = blk_;
    uint8_t d[5 + 128];
    d[0] = done >> 16; d[1] = done >> 8; d[2] = done; d[3] = n;
    if (!file_.seek(done, SeekSet) || (uint32_t)file_.read(d + 4, n) != n) return fail("อ่านไฟล์ภาพแฟลชไม่สำเร็จ");
    uint8_t out[16];
    size_t len = 0;
    if (!tx(cfg::CMD_WRITE_BLOCK, d, 4 + n, out, len) || len < 2 || out[0] != cfg::CMD_WRITE_BLOCK || out[1] != 0x00) {
      char b[160];
      snprintf(b, sizeof(b), "เขียนล้มเหลวที่ 0x%06lX — ใช้ Recovery ทันที", (unsigned long)done);
      return fail(b);
    }
    done += n;
    if (batteryHook && (done / blk_) % 16 == 0 && done < total && !batteryHook())
      return fail("แบตเตอรี่ตกระหว่างเขียน! ใช้ Recovery ทันที");
    if (done >= total) {
      file_.close();
      beginVerify();
    }
  }

  // H3: read the whole image back and compare before declaring success.
  void beginVerify() {
    file_ = LittleFS.open(imgPath_, "r");
    if (!file_) return fail("เปิดไฟล์ภาพเพื่อตรวจสอบไม่ได้ ใช้ Recovery");
    done = 0;
    setStage("verify");
    setMsg("ตรวจสอบข้อมูลในกล่องหลังเขียน (อ่านกลับ)");
    phase = Phase::Verify;
  }

  void doVerify() {
    uint32_t n = total - done;
    if (n > blk_) n = blk_;
    uint8_t d[4] = {(uint8_t)(done >> 16), (uint8_t)(done >> 8), (uint8_t)done, (uint8_t)n};
    uint8_t out[250];
    size_t len = 0;
    if (!tx(cfg::CMD_READ_BLOCK, d, 4, out, len) || len != n + 1 || out[0] != cfg::CMD_READ_BLOCK) {
      char b[160];
      snprintf(b, sizeof(b), "ตรวจสอบหลังเขียนล้มเหลวที่ 0x%06lX (อ่านกลับไม่ได้) ใช้ Recovery", (unsigned long)done);
      return fail(b);
    }
    uint8_t ref[128];
    if (!file_.seek(done, SeekSet) || (uint32_t)file_.read(ref, n) != n) return fail("อ่านไฟล์ภาพเพื่อเทียบไม่สำเร็จ");
    if (memcmp(ref, out + 1, n) != 0) {
      char b[160];
      snprintf(b, sizeof(b), "ข้อมูลในกล่องไม่ตรงกับไฟล์ที่ 0x%06lX ใช้ Recovery", (unsigned long)done);
      return fail(b);
    }
    done += n;
    if (done >= total) {
      file_.close();
      setStage("finish");
      setMsg("ปิดโหมดแฟลช / รีเซ็ต ECU");
      phase = Phase::Finish;
    }
  }

  void doFinish() {
    uint8_t out[16];
    size_t n = 0;
    const uint8_t d[1] = {cfg::SUB_FINISH};
    k_.request(cfg::CMD_FLASH_SESSION, d, 1, out, n, 1500);  // ECU may reset without answering
    done = total;
    resumable_ = false;
    // Only reached after Verify passed. A silent FINISH only means the ECU reset itself.
    setMsg(recovery_ ? "กู้ชีพกล่องสำเร็จ (ตรวจสอบแล้ว)" : "แฟลชสำเร็จ (ตรวจสอบแล้ว)");
    state = JobState::Done;
    phase = Phase::End;
  }
};
''',
    'ESP8266_Firmware/include/kline.h': r'''// Honda K-Line (ISO 9141-2 style) transport for ESP8266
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
''',
    'ESP8266_Firmware/include/livemap.h': r'''// Live-data decoding (Table 0x11 / 0x17) with a runtime-editable calibration map.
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
''',
    'ESP8266_Firmware/include/provision.h': r'''// Per-device secrets: Wi-Fi SSID / password and the app token.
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
static const uint32_t kMagic = 0x4D424B33UL;  // "MBK3": home Wi-Fi SSID/password + app token + setup code

struct Record {
  uint32_t magic;
  char ssid[33];   // home router SSID (typed in the app during setup)
  char pass[65];   // home router password (WPA2, 8-63 chars)
  char token[65];  // app token, generated by the device
  char code[17];   // one-time setup code as printed on the box; kept so a factory reset can reopen setup
  uint32_t crc;
};

struct Secrets {
  String ssid, pass, token, code;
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
  r.ssid[32] = r.pass[64] = r.token[64] = r.code[16] = 0;
  cur.ssid = r.ssid;
  cur.pass = r.pass;
  cur.token = r.token;
  cur.code = r.code;
  ready = cur.token.length() >= 32 && cur.ssid.length() > 0;
  return ready;
}

inline bool saveSecrets(const Secrets& s) {
  if (s.ssid.length() == 0 || s.ssid.length() > 32) return false;
  if (s.pass.length() < 8 || s.pass.length() > 63) return false;
  if (s.token.length() < 32 || s.token.length() > 64) return false;
  Record r;
  memset(&r, 0, sizeof(r));
  r.magic = kMagic;
  strncpy(r.ssid, s.ssid.c_str(), 32);
  strncpy(r.pass, s.pass.c_str(), 64);
  strncpy(r.token, s.token.c_str(), 64);
  strncpy(r.code, s.code.c_str(), 16);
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

// The Wi-Fi name and password come from the app (home router); only the app token is generated here.
inline String newToken() { return randomHex(32); }

// Factory reset (physical button held for 5 s): wipes the home Wi-Fi and the app token, keeps the
// setup code, so the box goes back to MB-SETUP and the same code opens setup again.
inline bool factoryReset() {
  if (cur.code.length() < 6) return false;  // nothing to reopen setup with
  Record r;
  memset(&r, 0, sizeof(r));
  r.magic = kMagic;
  strncpy(r.code, cur.code.c_str(), 16);
  r.crc = crc32(reinterpret_cast<const uint8_t*>(&r), offsetof(Record, crc));
  EEPROM.begin(sizeof(Record));
  EEPROM.put(0, r);
  if (!EEPROM.commit()) return false;
  loadSecrets();  // ready is false now (no token)
  return true;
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
// Setup is open while the box has no home Wi-Fi: first boot (setup.json present) or after a factory reset (code in EEPROM).
inline bool setupPending() { return !ready && (LittleFS.exists(kSetupFile) || cur.code.length() >= 6); }
#endif

// The code the box expects: from /setup.json on first boot, otherwise the copy kept in EEPROM.
inline String wantedCode() {
#ifdef MB_DEMO
  return String(kDemoCode);
#endif
  if (LittleFS.exists(kSetupFile)) {
    File f = LittleFS.open(kSetupFile, "r");
    if (!f) return String();
    String body = f.readString();
    f.close();
    int k = body.indexOf("\"code\"");
    if (k < 0) return String();
    int q1 = body.indexOf('"', body.indexOf(':', k) + 1);
    if (q1 < 0) return String();
    int q2 = body.indexOf('"', q1 + 1);
    if (q2 < 0) return String();
    return body.substring(q1 + 1, q2);
  }
  return cur.code;
}

inline bool codeMatchesFile(const String& entered) {
  String want = normalizeCode(wantedCode());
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
''',
    'ESP8266_Firmware/src/main.cpp': r'''// MotorBoy ECU Ecosystem - ESP8266 firmware
// Home Wi-Fi station + UDP discovery + app-exclusive HTTP API + Honda K-Line + Flash engine + OTA.
// Like a smart-home device: first setup uses a temporary "MB-SETUP" AP; after that the box joins the router.
#include <Arduino.h>
#include <math.h>
#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>
#include <WiFiUdp.h>
#include <LittleFS.h>
#include <Updater.h>
#include <ArduinoJson.h>

#include "config.h"
#include "kline.h"
#include "checksum.h"
#include "livemap.h"
#include "ecu_flash.h"
#include "box_mode.h"
#include "provision.h"

extern "C" uint32_t _FS_start;
extern "C" uint32_t _FS_end;

static ESP8266WebServer server(80);
static KLine kline;
static FlashJob job(kline);
static live::Data liveData;

void (*FlashJob::hook)() = nullptr;
bool (*FlashJob::batteryHook)() = nullptr;

static bool ecuConnected = false;

// Demo build (-D MB_DEMO): see demoPoll() and the MB_DEMO blocks below.
static const char* const DEMO_MSG = "โหมดจำลอง (DEMO): ไม่รองรับการอ่าน/เขียน ECU จริง";
static bool demoBuild() {
#ifdef MB_DEMO
  return true;
#else
  return false;
#endif
}

static bool liveOn = false;
static uint8_t ecuId[16];
static size_t ecuIdLen = 0;
static uint32_t rebootAt = 0;
static uint32_t lastPoll = 0;
static uint8_t pollTurn = 0;
static uint8_t failStreak = 0;

static File uploadFile;
static bool uploadOk = false;
static String uploadErr;
static bool otaOk = false;
static bool otaActive = false;  // between the start and the end of a /update upload (box mode Ota)
static String otaErr;
static bool otaFs = false;

// ------------------------------------------------------------------ security
// The token exists only in the EEPROM record. Before setup there is no token, so nothing matches.
static bool tokenEquals(const String& v) {
  if (!prov::ready) return false;
  const String& t = prov::cur.token;
  if (v.length() != t.length()) return false;
  uint8_t d = 0;
  for (size_t i = 0; i < t.length(); i++) d |= (uint8_t)(v[i] ^ t[i]);
  return d == 0;
}

// Only the MotorBoy app can call the API: it must send the app header.
// No URL token and no alternate header. A browser cannot reach the API or the UI.
static bool authorized() {
  return server.hasHeader("X-MotorBoy-App") && tokenEquals(server.header("X-MotorBoy-App"));
}

static void deny() {
  server.sendHeader("Cache-Control", "no-store");
  server.send(403, "text/plain; charset=utf-8", "403 Forbidden");
}

static void sendJson(JsonDocument& doc, int code = 200) {
  String out;
  serializeJson(doc, out);
  server.sendHeader("Cache-Control", "no-store");
  server.send(code, "application/json; charset=utf-8", out);
}

static void sendErr(int code, const String& msg);

// Every command handler asks the box mode table first (include/box_mode.h, docs/BOX_MODES.md).
static box::Mode boxMode() { return box::modeOf(job, otaActive); }
static bool gate(box::Cmd c) {
  box::Mode m = boxMode();
  if (box::allowed(m, c)) return true;
  sendErr(409, box::reason(m, c));
  return false;
}

static void sendErr(int code, const String& msg) {
  StaticJsonDocument<256> d;
  d["ok"] = false;
  d["error"] = msg;
  sendJson(d, code);
}

static void sendOk() {
  StaticJsonDocument<64> d;
  d["ok"] = true;
  sendJson(d);
}

typedef void (*Handler)();
static void route(const char* uri, HTTPMethod m, Handler fn) {
  server.on(uri, m, [fn]() {
    if (!authorized()) return deny();
    fn();
  });
}

// ------------------------------------------------------------------ helpers
static const char* mimeOf(const String& p) {
  if (p.endsWith(".html")) return "text/html; charset=utf-8";
  if (p.endsWith(".css")) return "text/css; charset=utf-8";
  if (p.endsWith(".js")) return "application/javascript; charset=utf-8";
  if (p.endsWith(".json")) return "application/json; charset=utf-8";
  if (p.endsWith(".svg")) return "image/svg+xml";
  if (p.endsWith(".png")) return "image/png";
  if (p.endsWith(".ico")) return "image/x-icon";
  return "application/octet-stream";
}

static size_t fileSize(const char* p) {
  File f = LittleFS.open(p, "r");
  if (!f) return 0;
  size_t s = f.size();
  f.close();
  return s;
}

static bool batteryAllowsFlash(String& why) {
  if (!ecuConnected) { why = "ยังไม่ได้เชื่อมต่อ ECU"; return false; }
  if (millis() - kline.stats.lastOkMs > 5000) { why = "ไม่มีข้อมูลสดล่าสุดจาก ECU"; return false; }
  if (!liveData.has[live::BAT]) { why = "ยังไม่ทราบแรงดันแบตเตอรี่"; return false; }
  if (liveData.val[live::BAT] <= cfg::BAT_CRIT_V) { why = "แบตเตอรี่วิกฤต ห้ามแฟลช"; return false; }
  return true;
}

static void serveIdle() { server.handleClient(); }

// H2: during a flash job livePoll() is paused, so take a fresh battery reading on demand.
// Returns false when the reading is missing or at/below BAT_CRIT_V.
static bool jobBatteryOk() {
  uint8_t buf[96];
  size_t n = 0;
  if (!kline.readTable(cfg::TABLE_ENGINE, buf, n)) return false;
  liveData.decode(cfg::TABLE_ENGINE, buf, n);
  return liveData.has[live::BAT] && liveData.val[live::BAT] > cfg::BAT_CRIT_V;
}

// ------------------------------------------------------------------ static files
static void handleStatic() {
  if (!authorized()) return deny();
  String p = server.uri();
  if (p.endsWith("/")) p += "index.html";
  if (p.indexOf("..") >= 0 || p.endsWith(".bin") || p == cfg::F_MAP) {
    server.send(404, "text/plain", "Not found");
    return;
  }
  File f = LittleFS.open(p, "r");
  if (!f || f.isDirectory()) {
    server.send(404, "text/plain", "Not found");
    return;
  }
  server.sendHeader("Cache-Control", "no-store");
  server.streamFile(f, mimeOf(p));
  f.close();
}

// ------------------------------------------------------------------ API
static void apiStatus() {
  DynamicJsonDocument d(1536);
  d["ver"] = MOTORBOY_VERSION;
  d["demo"] = demoBuild();
  d["uptime"] = millis() / 1000;
  d["heap"] = ESP.getFreeHeap();
  d["now"] = millis();
  JsonObject l = d.createNestedObject("link");
  l["ecu"] = ecuConnected;
  l["rtt"] = kline.stats.lastRtt;
  l["age"] = kline.stats.lastOkMs ? millis() - kline.stats.lastOkMs : 99999;
  l["ok"] = kline.stats.ok;
  l["err"] = kline.stats.err;
  l["live"] = liveOn;
  char idHex[40] = "";
  for (size_t i = 0; i < ecuIdLen; i++) sprintf(idHex + i * 2, "%02X", ecuId[i]);
  l["id"] = idHex;
  box::Mode bm = boxMode();
  d["mode"] = box::modeName(bm);
  JsonArray al = d.createNestedArray("allowed");
  for (uint8_t c = 0; c < box::CMD_COUNT; c++)
    if (box::allowed(bm, (box::Cmd)c)) al.add(box::cmdName((box::Cmd)c));
  JsonObject j = d.createNestedObject("job");
  j["kind"] = job.kindName();
  j["state"] = job.stateName();
  j["stage"] = job.stage;
  j["resumable"] = job.resumable();
  j["resumeAt"] = job.resumeAt();
  j["pct"] = job.pct();
  j["done"] = job.done;
  j["total"] = job.total;
  j["msg"] = job.msg;
  JsonObject f = d.createNestedObject("files");
  f["upload"] = fileSize(cfg::F_UPLOAD);
  f["dump"] = fileSize(cfg::F_DUMP);
  f["backup"] = fileSize(cfg::F_BACKUP);
  FSInfo fi;
  LittleFS.info(fi);
  f["free"] = fi.totalBytes - fi.usedBytes;
  sendJson(d);
}

static void apiLive() {
  DynamicJsonDocument d(1536);
  uint32_t since = server.arg("since").toInt();
  d["now"] = millis();
  d["seq"] = kline.stats.seq;
  d["rtt"] = kline.stats.lastRtt;
  d["age"] = kline.stats.lastOkMs ? millis() - kline.stats.lastOkMs : 99999;
  d["ecu"] = ecuConnected;
  for (uint8_t i = 0; i < live::N; i++) {
    if (liveData.has[i]) d[live::KEYS[i]] = liveData.val[i];
  }
  Beat b[KLine::RING];
  uint8_t c = kline.beatsSince(since, b, KLine::RING);
  JsonArray arr = d.createNestedArray("beats");
  for (uint8_t i = 0; i < c; i++) {
    JsonArray x = arr.createNestedArray();
    x.add(b[i].t);
    x.add(b[i].rtt);
  }
  sendJson(d);
}

static void apiConnect() {
  if (!gate(box::Cmd::Connect)) return;
  liveOn = false;
#ifdef MB_DEMO
  ecuConnected = true;
#else
  ecuConnected = kline.initEcu(ecuId, ecuIdLen);
#endif
  if (!ecuConnected) return sendErr(503, "ECU ไม่ตอบรับ ตรวจสายและสวิตช์กุญแจ");
  failStreak = 0;
  liveOn = true;
  sendOk();
}

static void apiLiveMode() {
  if (server.arg("on") != "1") { liveOn = false; return sendOk(); }  // turning live off is always safe
  if (!gate(box::Cmd::Live)) return;
  liveOn = ecuConnected;
  sendOk();
}

static void apiDtc() {
#ifdef MB_DEMO
  return sendErr(501, DEMO_MSG);
#endif
  if (!gate(box::Cmd::DtcRead)) return;
  if (!ecuConnected) return sendErr(503, "ยังไม่ได้เชื่อมต่อ ECU");
  uint8_t out[64];
  size_t n = 0;
  const uint8_t d0[1] = {0x00};
  bool wasLive = liveOn;
  liveOn = false;
  bool ok = kline.request(cfg::CMD_DTC_READ, d0, 1, out, n, 300);
  liveOn = wasLive;
  if (!ok || n < 2 || out[0] != cfg::CMD_DTC_READ) return sendErr(502, "อ่าน DTC ไม่สำเร็จ");
  DynamicJsonDocument doc(768);
  doc["ok"] = true;
  JsonArray codes = doc.createNestedArray("codes");
  for (size_t i = 2; i + 1 < n; i += 2) {
    if (out[i] == 0) break;
    JsonObject c = codes.createNestedObject();
    c["code"] = out[i];
    c["active"] = out[i + 1] != 0;
  }
  sendJson(doc);
}

static void apiDtcClear() {
#ifdef MB_DEMO
  return sendErr(501, DEMO_MSG);
#endif
  if (!gate(box::Cmd::DtcClear)) return;
  if (!ecuConnected) return sendErr(503, "ยังไม่ได้เชื่อมต่อ ECU");
  uint8_t out[16];
  size_t n = 0;
  const uint8_t d0[1] = {0x00};
  bool wasLive = liveOn;
  liveOn = false;
  bool ok = kline.request(cfg::CMD_DTC_CLEAR, d0, 1, out, n, 400);
  liveOn = wasLive;
  if (!ok) return sendErr(502, "ลบ DTC ไม่สำเร็จ");
  sendOk();
}

static void apiChecksum() {
  String mode = server.arg("mode");
  if (!gate(mode == "fix" ? box::Cmd::ChecksumFix : box::Cmd::Checksum)) return;
  String a = server.arg("algo");
  ck::Algo algo = a == "16" ? ck::SUM16 : (a == "32" ? ck::SUM32 : ck::AUTO);
  ck::Report r;
  bool ok = (mode == "fix") ? ck::fix(cfg::F_UPLOAD, algo, r) : ck::analyze(cfg::F_UPLOAD, r);
  if (!ok || !r.exists) return sendErr(404, "ยังไม่ได้เลือกไฟล์");
  DynamicJsonDocument d(384);
  d["ok"] = true;
  d["size"] = r.size;
  d["sizeKB"] = r.size / 1024;
  d["sizeOk"] = r.sizeOk;
  d["valid"] = r.valid;
  d["valid16"] = r.valid16;
  d["valid32"] = r.valid32;
  d["algo"] = r.algo == ck::SUM32 ? "SUM32" : (r.algo == ck::SUM16 ? "SUM16" : "none");
  d["fixed"] = r.fixed;
  d["stored"] = r.stored;
  sendJson(d);
}

static void apiDumpStart() {
#ifdef MB_DEMO
  return sendErr(501, DEMO_MSG);
#endif
  if (!gate(box::Cmd::DumpStart)) return;
  String err;
  if (!ecuConnected) return sendErr(503, "ยังไม่ได้เชื่อมต่อ ECU");
  liveOn = false;
  if (!job.startDump(err)) return sendErr(409, err);
  sendOk();
}

static void apiFlashStart() {
#ifdef MB_DEMO
  return sendErr(501, DEMO_MSG);
#endif
  if (!gate(box::Cmd::FlashStart)) return;
  if (!cfg::FLASH_WRITE_ENABLED) return sendErr(403, "การเขียน ECU ถูกล็อก (ยังไม่ทดสอบบนโต๊ะกับกล่องจริง)");
  String err;
  bool rec = server.arg("recovery") == "1";
  if (!batteryAllowsFlash(err)) return sendErr(412, err);
  liveOn = false;
  if (!job.startFlash(rec, err)) return sendErr(409, err);
  sendOk();
}

// Continue a write that failed mid-way (same gates as WRITE: demo off, write gate open, battery OK).
static void apiFlashResume() {
#ifdef MB_DEMO
  return sendErr(501, DEMO_MSG);
#endif
  if (!gate(box::Cmd::FlashResume)) return;
  if (!cfg::FLASH_WRITE_ENABLED) return sendErr(403, "การเขียน ECU ถูกล็อก (ยังไม่ทดสอบบนโต๊ะกับกล่องจริง)");
  String err;
  if (!batteryAllowsFlash(err)) return sendErr(412, err);
  liveOn = false;
  if (!job.startResume(err)) return sendErr(409, err);
  sendOk();
}

// Clears a finished job from the status. Does not touch the ECU; a resumable write stays resumable.
static void apiJobDismiss() {
  if (!gate(box::Cmd::Dismiss)) return;
  String err;
  if (!job.dismiss(err)) return sendErr(409, err);
  sendOk();
}

static void apiAbort() {
  if (!gate(box::Cmd::Abort)) return;
  if (!job.abort())
    return sendErr(409, "กำลังเข้าโหมดแฟลช/ลบ/เขียน/ตรวจสอบ ห้ามยกเลิกกลางคัน (ECU อาจค้าง) รอให้จบงาน");
  sendOk();
}

static void apiDownload() {
  if (!gate(box::Cmd::Download)) return;
  String w = server.arg("f");
  const char* p = w == "dump" ? cfg::F_DUMP : (w == "backup" ? cfg::F_BACKUP : (w == "upload" ? cfg::F_UPLOAD : nullptr));
  if (!p) return sendErr(400, "ไม่รู้จักไฟล์");
  File f = LittleFS.open(p, "r");
  if (!f) return sendErr(404, "ไม่พบไฟล์");
  String name = String("motorboy_") + w + ".bin";
  server.sendHeader("Content-Disposition", "attachment; filename=\"" + name + "\"");
  server.sendHeader("Cache-Control", "no-store");
  server.streamFile(f, "application/octet-stream");
  f.close();
}

static void apiMapGet() {
  DynamicJsonDocument d(1536);
  liveData.toJson(d.to<JsonObject>());
  sendJson(d);
}

static void apiMapSet() {
  if (!gate(box::Cmd::MapSet)) return;
  DynamicJsonDocument d(1536);
  if (deserializeJson(d, server.arg("plain")) != DeserializationError::Ok) return sendErr(400, "JSON ไม่ถูกต้อง");
  liveData.apply(d.as<JsonObjectConst>());
  if (!liveData.save()) return sendErr(500, "บันทึกไม่สำเร็จ");
  sendOk();
}

// BIN upload (multipart) -> /upload.bin
static void uploadDone() {
  if (!authorized()) return deny();
  if (!uploadOk) return sendErr(400, uploadErr.length() ? uploadErr : "อัปโหลดล้มเหลว");
  DynamicJsonDocument d(192);
  d["ok"] = true;
  d["size"] = fileSize(cfg::F_UPLOAD);
  d["sizeKB"] = fileSize(cfg::F_UPLOAD) / 1024;
  sendJson(d);
}

static void uploadData() {
  HTTPUpload& up = server.upload();
  if (up.status == UPLOAD_FILE_START) {
    uploadOk = false;
    uploadErr = "";
    if (!authorized()) { uploadErr = "forbidden"; return; }
    if (!box::allowed(boxMode(), box::Cmd::Upload)) { uploadErr = box::reason(boxMode(), box::Cmd::Upload); return; }
    uploadFile = LittleFS.open(cfg::F_UPLOAD, "w");
    if (!uploadFile) uploadErr = "เปิดไฟล์ไม่ได้";
    else uploadOk = true;
  } else if (up.status == UPLOAD_FILE_WRITE) {
    if (uploadOk && uploadFile) {
      if (uploadFile.write(up.buf, up.currentSize) != up.currentSize) {
        uploadOk = false;
        uploadErr = "พื้นที่ไม่พอ";
      }
    }
  } else if (up.status == UPLOAD_FILE_END) {
    if (uploadFile) uploadFile.close();
    if (uploadOk && !ck::sizeSupported(fileSize(cfg::F_UPLOAD))) {
      uploadOk = false;
      uploadErr = "ขนาดไฟล์ไม่รองรับ (รองรับ 32/48/64/96/128/192/256/384 KB)";
      LittleFS.remove(cfg::F_UPLOAD);
    }
  } else if (up.status == UPLOAD_FILE_ABORTED) {
    if (uploadFile) uploadFile.close();
    LittleFS.remove(cfg::F_UPLOAD);
    uploadOk = false;
  }
}

// ------------------------------------------------------------------ OTA (/update)
// multipart field name "firmware" -> sketch, "filesystem" -> LittleFS image
static void otaDone() {
  otaActive = false;
  if (!authorized()) return deny();
  bool ok = otaOk && !Update.hasError();
  if (ok) {
    StaticJsonDocument<96> d;
    d["ok"] = true;
    d["target"] = otaFs ? "filesystem" : "firmware";
    d["reboot"] = true;
    sendJson(d);
    rebootAt = millis() + 900;
  } else {
    sendErr(500, otaErr.length() ? otaErr : String("OTA ล้มเหลว"));
    if (!otaFs) rebootAt = 0;
  }
}

static void otaData() {
  HTTPUpload& up = server.upload();
  if (up.status == UPLOAD_FILE_START) {
    otaOk = false;
    otaErr = "";
    if (!authorized()) { otaErr = "forbidden"; return; }
    if (!box::allowed(boxMode(), box::Cmd::Ota)) { otaErr = box::reason(boxMode(), box::Cmd::Ota); return; }
    otaActive = true;  // cleared in otaDone (also after an aborted upload)
    otaFs = (up.name == "filesystem");
    Update.runAsync(true);
    bool begun;
    if (otaFs) {
      size_t fsSize = (size_t)&_FS_end - (size_t)&_FS_start;
      LittleFS.end();
      begun = Update.begin(fsSize, U_FS);
    } else {
      size_t maxSketch = (ESP.getFreeSketchSpace() - 0x1000) & 0xFFFFF000;
      begun = Update.begin(maxSketch, U_FLASH);
    }
    if (!begun) otaErr = Update.getErrorString();
    else otaOk = true;
  } else if (up.status == UPLOAD_FILE_WRITE) {
    if (otaOk && Update.write(up.buf, up.currentSize) != up.currentSize) {
      otaOk = false;
      otaErr = Update.getErrorString();
    }
  } else if (up.status == UPLOAD_FILE_END) {
    if (otaOk && !Update.end(true)) {
      otaOk = false;
      otaErr = Update.getErrorString();
    }
    if (!otaOk && otaFs) rebootAt = millis() + 900;  // FS was unmounted: restart to recover
  } else if (up.status == UPLOAD_FILE_ABORTED) {
    otaActive = false;
    Update.end();
    otaOk = false;
    otaErr = "aborted";
    if (otaFs) rebootAt = millis() + 900;
  }
}

// ------------------------------------------------------------------ live polling
// Demo build (-D MB_DEMO): no K-Line. Values sweep slowly so the UI and the app can be
// checked end to end (setup, live data, OTA) without a car. Flash/DTC are refused.
#ifdef MB_DEMO
static void demoPoll() {
  float ph = (millis() % 20000) / 20000.0f * 6.2831853f;
  float s = sinf(ph);
  liveData.val[live::RPM] = 1500.0f + 900.0f * s;
  liveData.val[live::TPS] = 15.0f + 10.0f * (s + 1.0f) / 2.0f;
  liveData.val[live::BAT] = 13.9f + 0.2f * sinf(ph * 3.0f);
  liveData.val[live::ECT] = 88.0f + 4.0f * s;
  liveData.val[live::O2] = 0.45f + 0.4f * s;
  liveData.val[live::IGN] = 14.0f + 6.0f * s;
  liveData.val[live::INJ] = 2.5f + 1.0f * s;
  for (int i = 0; i < live::N; i++) liveData.has[i] = true;
}
#endif

static void livePoll() {
  if (!ecuConnected || !liveOn) return;
  uint32_t now = millis();
  if (now - lastPoll < 110) return;
  lastPoll = now;
#ifdef MB_DEMO
  demoPoll();
  return;
#endif
  uint8_t tbl = (pollTurn++ & 1) ? cfg::TABLE_O2_IGN : cfg::TABLE_ENGINE;
  uint8_t buf[96];
  size_t n = 0;
  if (kline.readTable(tbl, buf, n)) {
    liveData.decode(tbl, buf, n);
    failStreak = 0;
  } else if (++failStreak >= 8) {
    ecuConnected = false;
    liveOn = false;
  }
}

// ------------------------------------------------------------------ setup / loop
// Before setup: open "MB-SETUP" AP (only /api/setup works). After setup: station on the home
// router (SSID/password given in the app). The box has no AP afterwards; it reconnects by itself.
static void setupWifi() {
  WiFi.persistent(false);
  if (prov::ready) {
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    WiFi.begin(prov::cur.ssid.c_str(), prov::cur.pass.c_str());
  } else {
    WiFi.mode(WIFI_AP);
    WiFi.softAPConfig(IPAddress(192, 168, 4, 1), IPAddress(192, 168, 4, 1), IPAddress(255, 255, 255, 0));
    WiFi.softAP(prov::kSetupSsid, nullptr, cfg::WIFI_CHANNEL, false, cfg::WIFI_MAX_CLIENTS);
  }
}

// ------------------------------------------------------------------ UDP discovery (no token)
// The app broadcasts "MOTORBOY?" on the home LAN; the box answers "MOTORBOY {json}" with its
// name, version, setup state and IP. No secret is sent here.
static WiFiUDP disco;
static const uint16_t DISCO_PORT = 47808;

static void discoveryPoll() {
  int n = disco.parsePacket();
  if (n <= 0) return;
  char buf[24] = {0};
  disco.read(buf, n < 23 ? n : 23);
  if (strncmp(buf, "MOTORBOY?", 9) != 0) return;
  String reply = String("MOTORBOY {\"name\":\"MotorBoy\",\"ver\":\"") + MOTORBOY_VERSION +
                 "\",\"provisioned\":" + (prov::ready ? "true" : "false") +
                 ",\"ip\":\"" + WiFi.localIP().toString() + "\"}";
  disco.beginPacket(disco.remoteIP(), disco.remotePort());
  disco.write(reinterpret_cast<const uint8_t*>(reply.c_str()), reply.length());
  disco.endPacket();
}

// ------------------------------------------------------------------ first-time setup (no token yet)
static uint8_t setupFails = 0;  // wrong codes since boot; 5 wrong codes lock setup until restart

static void apiSetupStatus() {
  DynamicJsonDocument d(128);
  d["provisioned"] = prov::ready;
  d["setupPending"] = prov::setupPending();
  sendJson(d);
}

static void apiSetup() {
  if (prov::ready) return sendErr(409, "เครื่องถูกตั้งค่าแล้ว");
  if (!prov::setupPending()) return sendErr(409, "ไม่มีรายการตั้งค่าที่รอดำเนินการ");
  if (setupFails >= 5) return sendErr(429, "ใส่รหัสผิดเกินกำหนด รีสตาร์ทกล่องแล้วลองใหม่");
  StaticJsonDocument<384> in;
  if (deserializeJson(in, server.arg("plain")) || !in.containsKey("code") ||
      !in.containsKey("wifiSsid") || !in.containsKey("wifiPass")) {
    return sendErr(400, "ข้อมูลไม่ถูกต้อง");
  }
  String code = in["code"].as<String>();
  if (!prov::codeMatches(code)) {
    setupFails++;
    return sendErr(403, "รหัสตั้งค่าไม่ถูกต้อง");
  }
  prov::Secrets s;
  s.ssid = in["wifiSsid"].as<String>();
  s.pass = in["wifiPass"].as<String>();
  s.token = prov::newToken();
  s.code = prov::wantedCode();  // kept in EEPROM so a factory reset can reopen setup
  if (s.ssid.length() == 0 || s.ssid.length() > 32) return sendErr(400, "ชื่อ Wi-Fi ไม่ถูกต้อง");
  if (s.pass.length() < 8 || s.pass.length() > 63) return sendErr(400, "รหัส Wi-Fi ต้องมี 8-63 ตัวอักษร");
  if (!prov::saveSecrets(s)) return sendErr(500, "บันทึกค่าไม่สำเร็จ");
  LittleFS.remove(prov::kSetupFile);
  DynamicJsonDocument d(128);  // the Wi-Fi password is never echoed back
  d["ok"] = true;
  d["token"] = s.token;
  sendJson(d);
  rebootAt = millis() + 900;  // restart so the AP comes up with the new secrets
}

// ------------------------------------------------------------------ factory reset button
// The FLASH button on NodeMCU / D1 mini is GPIO0. Holding it for 5 s while the box is set up wipes
// the home Wi-Fi and token and reboots into MB-SETUP. GPIO0 is not used by the K-Line or the wiring.
static const uint8_t RESET_PIN = 0;
static const uint32_t RESET_HOLD_MS = 5000;
static uint32_t resetPressedAt = 0;

static void factoryResetPoll() {
  if (!prov::ready || job.busy()) { resetPressedAt = 0; return; }
  if (digitalRead(RESET_PIN) != LOW) { resetPressedAt = 0; return; }
  if (!resetPressedAt) { resetPressedAt = millis(); return; }
  if (millis() - resetPressedAt < RESET_HOLD_MS) return;
  resetPressedAt = 0;
  if (prov::factoryReset()) {
    Serial1.println("factory reset: back to MB-SETUP");
    rebootAt = millis() + 900;
  }
}

void setup() {
  Serial1.begin(115200);  // debug on GPIO2 (UART0 is used by K-Line)
  Serial1.printf("\nMotorBoy ECU %s\n", MOTORBOY_VERSION);
  if (!LittleFS.begin()) {
    LittleFS.format();
    LittleFS.begin();
  }
  prov::loadSecrets();
  liveData.load();
  setupWifi();
  disco.begin(DISCO_PORT);
  pinMode(RESET_PIN, INPUT_PULLUP);
  kline.begin();
  FlashJob::hook = serveIdle;
  FlashJob::batteryHook = jobBatteryOk;

  server.collectHeaders("X-MotorBoy-App");
  server.on("/api/setup/status", HTTP_GET, apiSetupStatus);  // no token: needed before setup
  server.on("/api/setup", HTTP_POST, apiSetup);

  route("/api/status", HTTP_GET, apiStatus);
  route("/api/live", HTTP_GET, apiLive);
  route("/api/connect", HTTP_POST, apiConnect);
  route("/api/livemode", HTTP_POST, apiLiveMode);
  route("/api/dtc", HTTP_GET, apiDtc);
  route("/api/dtc/clear", HTTP_POST, apiDtcClear);
  route("/api/checksum", HTTP_POST, apiChecksum);
  route("/api/dump/start", HTTP_POST, apiDumpStart);
  route("/api/flash/start", HTTP_POST, apiFlashStart);
  route("/api/abort", HTTP_POST, apiAbort);
  route("/api/flash/resume", HTTP_POST, apiFlashResume);
  route("/api/job/dismiss", HTTP_POST, apiJobDismiss);
  route("/api/download", HTTP_GET, apiDownload);
  route("/api/map", HTTP_GET, apiMapGet);
  route("/api/map", HTTP_POST, apiMapSet);
  server.on("/api/upload", HTTP_POST, uploadDone, uploadData);
  server.on("/update", HTTP_POST, otaDone, otaData);
  server.onNotFound(handleStatic);
  server.begin();
}

void loop() {
  server.handleClient();
  discoveryPoll();
  factoryResetPoll();
  job.step();
  if (!job.busy()) livePoll();
  if (rebootAt && (int32_t)(millis() - rebootAt) >= 0) {
    delay(50);
    ESP.restart();
  }
}
''',
    'ESP8266_Firmware/ui_v2/index.html': r'''<!doctype html>
<html lang="th">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#090c10">
<meta name="color-scheme" content="dark">
<title>MotorBoy DocTor S.1 · K-Line ECU</title>
<style>
:root{
  --bg:#090c10; --card:#11161f; --line:#1e2838;
  --cy:#00f0ff; --red:#ff2a4b; --amb:#ffb800; --grn:#00e676;
  --txt:#d8e2f0; --dim:#6b7a90;
  --mono:Consolas,"Courier New",monospace;
  --sans:system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans Thai",sans-serif;
}
*{box-sizing:border-box}
html,body{margin:0;min-height:100%}
body{
  background-color:var(--bg);
  background-image:
    repeating-linear-gradient(45deg,rgba(255,255,255,.012) 0 2px,transparent 2px 4px),
    linear-gradient(rgba(0,240,255,.035) 1px,transparent 1px),
    linear-gradient(90deg,rgba(0,240,255,.035) 1px,transparent 1px);
  background-size:auto,24px 24px,24px 24px;
  color:var(--txt);font:14px/1.4 var(--sans);-webkit-tap-highlight-color:transparent;
  padding:64px 0 86px;
}
button{font:inherit;color:inherit}
.mono{font-family:var(--mono)}
.wrap{max-width:520px;margin:0 auto;padding:0 12px}

/* top bar */
.top{position:fixed;top:0;left:0;right:0;z-index:10;height:52px;display:flex;align-items:center;justify-content:space-between;
  padding:0 14px;background:rgba(9,12,16,.94);border-bottom:1px solid var(--line);backdrop-filter:blur(6px)}
.top{gap:10px}
.brand{font-weight:800;letter-spacing:.06em;font-size:12px;white-space:nowrap;flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis}
.pill{white-space:nowrap;flex:0 0 auto;max-width:55%;min-width:0;overflow:hidden}
.brand b{color:var(--cy)}
.pill{display:flex;align-items:center;gap:8px;border:1px solid var(--line);background:var(--card);border-radius:999px;
  padding:6px 12px;font:600 11px var(--mono);letter-spacing:.08em;cursor:pointer}
.dot{width:8px;height:8px;border-radius:50%;background:var(--dim)}
.pill.on .dot{background:var(--grn);box-shadow:0 0 8px var(--grn);animation:pulse 1.6s infinite}
.pill.wait .dot{background:var(--amb);animation:pulse 1s infinite}
.pill.off .dot{background:var(--red)}
.pill.demo .dot{background:var(--cy);box-shadow:0 0 8px var(--cy);animation:pulse 2s infinite}
@keyframes pulse{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.35;transform:scale(.8)}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}

@media (max-width:400px){ .brand .sub{display:none} .brand{font-size:11px;letter-spacing:.02em} .pill{font-size:10px;padding:5px 9px;gap:6px} .top{padding:0 10px;gap:8px} }
/* 320-360 px phones: keep brand + status pill on one row without overlapping */
@media (max-width:360px){ .brand{font-size:10px;letter-spacing:0} .pill{font-size:9px;padding:4px 7px;gap:5px} .pill .dot{width:6px;height:6px} .top{padding:0 8px;gap:6px} }

/* bottom tabs */
.tabs{position:fixed;bottom:0;left:0;right:0;z-index:10;display:grid;grid-template-columns:repeat(4,1fr);
  background:rgba(9,12,16,.96);border-top:1px solid var(--line);padding-bottom:env(safe-area-inset-bottom)}
.tab{background:none;border:0;padding:10px 4px 12px;display:flex;flex-direction:column;align-items:center;gap:4px;
  color:var(--dim);font:700 10px var(--mono);letter-spacing:.12em;cursor:pointer;min-height:56px}
.tab svg{width:22px;height:22px;stroke:currentColor;fill:none;stroke-width:2}
.tab.act{color:var(--cy);text-shadow:0 0 10px rgba(0,240,255,.5)}

/* cards */
.card{position:relative;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px;margin-bottom:12px}
.card::before{content:"";position:absolute;left:-1px;top:-1px;bottom:-1px;width:3px;background:var(--cy);border-radius:8px 0 0 8px}
.card.warn::before{background:var(--amb)} .card.crit::before{background:var(--red)} .card.ok::before{background:var(--grn)}
.lbl{font-size:10px;letter-spacing:.14em;color:var(--dim);text-transform:uppercase;font-weight:700}
.val{font:700 26px var(--mono);margin-top:4px;color:var(--cy);text-shadow:0 0 12px rgba(0,240,255,.25)}
.val small{font-size:12px;color:var(--dim);font-weight:600;margin-left:4px}
.na{color:var(--dim)!important;text-shadow:none!important;font-size:18px}
.bar{height:6px;background:#0b0f15;border:1px solid var(--line);border-radius:4px;overflow:hidden;margin-top:8px}
.bar i{display:block;height:100%;width:0;background:linear-gradient(90deg,var(--cy),#7af7ff);transition:width .25s}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.grid2 .card{margin:0}

/* telemetry */
.hero{text-align:center;padding:12px 14px 10px}
.gauge{width:100%;max-width:340px;display:block;margin:0 auto}
.rpm{font:800 44px var(--mono);margin-top:-30px;letter-spacing:.02em;color:var(--cy);text-shadow:0 0 18px rgba(0,240,255,.35)}
.rpm small{font-size:12px;color:var(--dim);letter-spacing:.14em;margin-left:6px}
.strip{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:10px;border-top:1px solid var(--line);padding-top:10px}
.strip div{text-align:center}
.strip .val{font-size:18px}
.nosig{display:none;margin-top:8px;color:var(--amb);font:600 12px var(--mono);letter-spacing:.08em}
.nosig.show{display:block}

/* dtc */
.hdr{display:flex;justify-content:space-between;align-items:center;margin:4px 2px 10px}
.count{font:800 22px var(--mono)}
.count.hot{color:var(--red);text-shadow:0 0 12px rgba(255,42,75,.45)}
.dtc{border-left:3px solid var(--line)}
.dtc.current{border-left-color:var(--red)} .dtc.stored{border-left-color:var(--amb)} .dtc.clean{border-left-color:var(--grn)}
.row{display:flex;justify-content:space-between;align-items:center;gap:10px}
.badge{font:700 10px var(--mono);letter-spacing:.1em;padding:3px 8px;border-radius:4px;border:1px solid}
.badge.red{color:var(--red);border-color:var(--red);background:rgba(255,42,75,.1)}
.badge.amb{color:var(--amb);border-color:var(--amb);background:rgba(255,184,0,.1)}
.badge.grn{color:var(--grn);border-color:var(--grn);background:rgba(0,230,118,.1)}
.badge.cy{color:var(--cy);border-color:var(--cy);background:rgba(0,240,255,.08)}
.desc{color:var(--dim);font-size:12px;margin-top:6px}

/* buttons */
.btn{width:100%;min-height:48px;border-radius:8px;border:1px solid;background:transparent;font:800 13px var(--mono);
  letter-spacing:.12em;cursor:pointer;margin-top:10px;transition:filter .15s}
.btn:disabled{opacity:.35;cursor:not-allowed;box-shadow:none!important}
.btn-red{border-color:var(--red);color:#fff;background:linear-gradient(180deg,rgba(255,42,75,.35),rgba(255,42,75,.15));box-shadow:0 0 18px rgba(255,42,75,.45)}
.btn-cy{border-color:var(--cy);color:#00131a;background:linear-gradient(180deg,#34f5ff,#00c8d6);box-shadow:0 0 18px rgba(0,240,255,.35)}
.btn-out{border-color:var(--cy);color:var(--cy);background:transparent}
.sel{width:100%;min-height:44px;border-radius:8px;border:1px solid var(--cy);background:#07111c;color:var(--txt);font:600 14px var(--mono);padding:8px;margin:6px 0 8px}
.btn-out-red{border-color:var(--red);color:var(--red);background:transparent}
.btn:not(:disabled):active{filter:brightness(1.25)}

/* flasher */
.safe{display:flex;justify-content:space-between;align-items:center;gap:10px}
.safe.lock{border-color:rgba(255,42,75,.5)}
.safe .big{font:800 18px var(--mono)}
.safe .big.g{color:var(--grn);text-shadow:0 0 10px rgba(0,230,118,.4)}
.safe .big.r{color:var(--red);text-shadow:0 0 10px rgba(255,42,75,.45)}
.drop{display:block;margin-top:10px;border:1px dashed #2a3a50;border-radius:8px;padding:16px;text-align:center;cursor:pointer;background:#0d121a}
.drop:hover,.drop.over{border-color:var(--cy)}
.drop input{display:none}
.stripe{height:14px;margin-top:10px;border-radius:4px;border:1px solid var(--line);background:#0b0f15;overflow:hidden}
.stripe i{display:block;height:100%;width:0;background:repeating-linear-gradient(45deg,var(--cy) 0 10px,#0096a3 10px 20px);
  background-size:28px 28px;animation:stripes 1s linear infinite;transition:width .3s}
@keyframes stripes{to{background-position:28px 0}}
.term{margin-top:12px;height:180px;overflow:auto;background:#05080c;border:1px solid var(--line);border-radius:8px;
  padding:10px;font:12px/1.5 var(--mono);color:#9fe9ff;white-space:pre-wrap}
.term .w{color:var(--amb)} .term .e{color:var(--red)} .term .s{color:var(--grn)} .term .t{color:var(--dim)}
.chip{display:inline-block;font:700 11px var(--mono);padding:3px 8px;border:1px solid var(--line);border-radius:4px;color:var(--dim);margin:6px 6px 0 0}
.chip.on{color:var(--grn);border-color:var(--grn)}
.hide{display:none!important}
.hcard{display:flex;justify-content:space-between;align-items:flex-start;gap:10px}
.hcard .nm{font-weight:700}
.hcard .det{color:var(--dim);font-size:12px;margin-top:4px}
.sumrow{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin:10px 0}
.sumrow div{border:1px solid var(--line);border-radius:6px;text-align:center;padding:8px 2px;font:700 18px var(--mono)}
.sumrow small{display:block;font:600 9px var(--mono);letter-spacing:.1em;color:var(--dim)}
.seg{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-top:10px}
.seg-b{border:1px solid var(--line);background:transparent;border-radius:6px;padding:8px 0;font:700 11px var(--mono);color:var(--dim);cursor:pointer}
.seg-b.act{color:var(--cy);border-color:var(--cy);background:rgba(0,240,255,.08)}
.ckgrid{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:10px}
.ckgrid div{border:1px solid var(--line);border-radius:6px;padding:6px 8px;min-width:0}
.ckgrid small{display:block;font:700 9px var(--mono);letter-spacing:.1em;color:var(--dim)}
.ckgrid b{font:700 14px var(--mono);overflow-wrap:anywhere}
.disc{font-size:12px;color:var(--amb);border:1px solid rgba(255,184,0,.35);border-radius:6px;padding:8px 10px;margin:10px 0;background:rgba(255,184,0,.06)}
</style>
</head>
<body>

<header class="top">
  <div class="brand">MOTORBOY <b>DOCTOR S.1</b><span class="sub"> · K-LINE</span></div>
  <button id="pill" class="pill off" type="button" aria-live="polite"><span class="dot"></span><span id="pill-txt">OFFLINE</span></button>
</header>

<main class="wrap">

  <!-- ============ VIEW 1: TELEMETRY ============ -->
  <section id="v-tele">
    <div class="card hero">
      <svg class="gauge" viewBox="0 0 300 170" role="img" aria-label="Tachometer">
        <defs>
          <linearGradient id="gg" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" stop-color="#00f0ff"/>
            <stop offset="0.6" stop-color="#ffb800"/>
            <stop offset="0.85" stop-color="#ff2a4b"/>
          </linearGradient>
        </defs>
        <path d="M 20 150 A 130 130 0 0 1 280 150" fill="none" stroke="#1a2232" stroke-width="16" stroke-linecap="round"/>
        <path id="garc" d="M 20 150 A 130 130 0 0 1 280 150" fill="none" stroke="url(#gg)" stroke-width="16" stroke-linecap="round"
              stroke-dasharray="408.4" stroke-dashoffset="408.4" style="transition:stroke-dashoffset .2s linear;filter:drop-shadow(0 0 6px rgba(0,240,255,.35))"/>
        <g font-family="Consolas,'Courier New',monospace" font-size="11" fill="#6b7a90" text-anchor="middle">
          <text x="20" y="168">0</text><text x="150" y="30">7K</text><text x="280" y="168">14K</text>
        </g>
      </svg>
      <div class="rpm"><span id="rpm">----</span><small>RPM</small></div>
      <div class="strip">
        <div><div class="lbl">SPEED (km/h)</div><div class="val na" id="spd">N/A</div></div>
        <div><div class="lbl">GEAR</div><div class="val na" id="gear">N/A</div></div>
        <div><div class="lbl">IGNITION ADVANCE (°)</div><div class="val" id="ign">--</div></div>
      </div>
      <div class="nosig" id="nosig">NO ECU SIGNAL · แตะสถานะด้านบนเพื่อเชื่อมต่อ</div>
    </div>

    <div class="grid2">
      <div class="card"><div class="lbl">TPS (%)</div><div class="val" id="tps">--<small>%</small></div><div class="bar"><i id="tps-b"></i></div></div>
      <div class="card"><div class="lbl">ECT (°C)</div><div class="val" id="ect">--<small>°C</small></div><div class="bar"><i id="ect-b"></i></div></div>
      <div class="card"><div class="lbl">IAT (°C) · MAP (kPa)</div><div class="val na" id="iat">N/A</div><div class="lbl" style="margin-top:6px">MAP: <span class="na">N/A</span></div></div>
      <div class="card"><div class="lbl">BATTERY VOLTAGE (V)</div><div class="val" id="bat">--<small>V</small></div></div>
      <div class="card"><div class="lbl">INJECTOR PULSE (ms)</div><div class="val" id="inj">--<small>ms</small></div></div>
      <div class="card"><div class="lbl">O2 SENSOR (V)</div><div class="val" id="o2">--<small>V</small></div></div>
    </div>
  </section>

  <!-- ============ VIEW 2: DTC ============ -->
  <section id="v-dtc" class="hide">
    <div class="hdr">
      <div><div class="lbl">ACTIVE FAULTS</div><div class="count" id="dtc-count">--</div></div>
      <span class="chip" id="dtc-time">ยังไม่ได้อ่าน</span>
    </div>
    <div id="dtc-list"></div>
    <button class="btn btn-out" id="btn-read" type="button">REFRESH / READ CODES</button>
    <button class="btn btn-red" id="btn-clear" type="button" disabled>CLEAR DTC CODES</button>
    <p class="desc" style="margin-top:12px">คำอธิบายรหัสยังว่างจนกว่าจะมีตารางที่ยืนยันแล้วจาก spec ของรุ่น ECU</p>
  </section>

  <!-- ============ VIEW 4: HEALTH ============ -->
  <section id="v-health" class="hide">
    <div class="disc">เกณฑ์ตรวจเป็นค่าร่าง ยังไม่ได้ยืนยันกับ ECU จริง เฟิร์มแวร์ไม่ได้ทำ diagnostic เอง หน้านี้ประเมินจากข้อมูล live ที่เห็นบนเบราว์เซอร์ ทำขณะเครื่องติดเพื่อให้ TPS และ O2 มีข้อมูลพอ</div>
    <button class="btn btn-cy" id="btn-scan" type="button">RUN HEALTH SCAN (10 s)</button>
    <div class="stripe hide" id="scan-wrap"><i id="scan-bar"></i></div>
    <div class="desc" id="scan-txt">พร้อมตรวจ</div>
    <div class="sumrow" id="health-sum"></div>
    <div id="health-list"></div>
  </section>

  <!-- ============ VIEW 3: FLASHER ============ -->
  <section id="v-flash" class="hide">
    <div class="card safe" id="safe-card">
      <div><div class="lbl">BATTERY SAFETY</div><div class="big" id="safe-txt">--</div></div>
      <div class="val" style="font-size:20px" id="safe-v">--<small>V</small></div>
    </div>

    <div class="card">
      <div class="lbl">ECU MODEL ID</div>
      <div class="val mono" style="font-size:18px" id="ecu-id">—</div>
      <div class="desc" id="ecu-model">รุ่น: UNKNOWN · ยังไม่มีตารางแมปรุ่น</div>
    </div>

    <div class="card" id="file-card">
      <div class="lbl">FIRMWARE FILE (.BIN)</div>
      <label class="drop" id="drop">
        <input type="file" id="file" accept=".bin,application/octet-stream">
        <div id="file-name">แตะเพื่อเลือกไฟล์ .bin หรือวางไฟล์ที่นี่</div>
        <div class="desc mono" id="file-size">ขนาดที่รองรับ: 32 / 48 / 64 / 96 / 128 / 192 / 256 / 384 KB</div>
      </label>
      <div id="file-badges"></div>
    </div>

    <div class="card hide" id="prof-card">
      <div class="lbl">โปรไฟล์ ECU · จับคู่อัตโนมัติ (แอป)</div>
      <div class="desc mono">ECM ID: <span id="prof-ecm">—</span></div>
      <div class="desc mono">ขนาดไฟล์: <span id="prof-size">—</span></div>
      <div class="desc" id="prof-match">เชื่อมต่อ ECU เพื่อจับคู่โปรไฟล์</div>
      <label class="lbl" for="prof-model">ชื่อรุ่นรถ (ถ้ารู้)</label>
      <input id="prof-model" class="sel" type="text" maxlength="40" placeholder="เช่น Honda Civic 2001">
      <input id="prof-year" class="sel" type="text" maxlength="12" placeholder="ปี เช่น 2001-2003">
      <input id="prof-code" class="sel" type="text" maxlength="32" placeholder="รหัสกล่อง ECU (ถ้ารู้)">
      <button class="btn btn-cy" id="btn-prof-save" type="button" disabled>บันทึกโปรไฟล์นี้</button>
      <div class="desc mono" id="prof-next"></div>
      <button class="btn btn-out" id="btn-prof-reset" type="button">เริ่มรอบใหม่ (นับเป็น read0)</button>
      <button class="btn btn-out" id="btn-prof-export" type="button">ส่งออกข้อมูลที่เรียนรู้ (Downloads)</button>
      <div class="desc mono" id="prof-msg"></div>
    </div>

    <div class="card hide" id="ota-card">
      <div class="lbl">OTA · อัปเดตผ่านแอป</div>
      <div class="desc" id="ota-note">ยังไม่ได้ตรวจ</div>
      <div class="desc mono" id="ota-prog"></div>
      <button class="btn btn-out" id="btn-ota-check" type="button">ตรวจไฟล์อัปเดต</button>
      <label class="lbl" for="ota-ver">เลือกเวอร์ชัน (ใหม่หรือย้อนกลับ)</label>
      <select id="ota-ver" class="sel" aria-label="เลือกเวอร์ชันเฟิร์มแวร์"></select>
      <div class="desc" id="ota-warn"></div>
      <button class="btn btn-out" id="btn-ota-get" type="button" disabled>ดาวน์โหลดเวอร์ชันที่เลือก</button>
      <button class="btn btn-cy" id="btn-ota-push" type="button" disabled>ส่งอัปเดตเข้า ECU</button>
    </div>

    <div class="card" id="ck-card">
      <div class="row"><div class="lbl">CHECKSUM</div><span class="badge cy" id="ck-badge">ยังไม่ตรวจ</span></div>
      <div class="seg" role="group" aria-label="Checksum algorithm">
        <button class="seg-b act" data-algo="auto" type="button">AUTO</button>
        <button class="seg-b" data-algo="16" type="button">SUM16</button>
        <button class="seg-b" data-algo="32" type="button">SUM32</button>
      </div>
      <div class="ckgrid">
        <div><small>OFFSET (ตำแหน่งค่า checksum)</small><b id="ck-off">--</b></div>
        <div><small>STORED (ค่าในไฟล์)</small><b id="ck-stored">--</b></div>
        <div><small>SUM16</small><b id="ck-v16">--</b></div>
        <div><small>SUM32</small><b id="ck-v32">--</b></div>
      </div>
      <div class="desc" id="ck-note">เลือกไฟล์ .bin ก่อน</div>
      <button class="btn btn-out" id="btn-ck" type="button" disabled>CHECK (AUTO)</button>
      <button class="btn btn-out-red" id="btn-fix" type="button" disabled>FIX CHECKSUM</button>
    </div>

    <div class="card">
      <div class="row"><div class="lbl">PROGRESS</div><div class="mono" id="pct">0%</div></div>
      <div class="stripe"><i id="pbar"></i></div>
      <div class="desc" id="stage">พร้อม</div>
      <div class="desc mono" id="mode-txt" style="font-size:.72rem">โหมดกล่อง: —</div>
      <button class="btn btn-cy" id="btn-write" type="button" disabled title="ล็อก: ยังไม่ทดสอบบนโต๊ะกับกล่องจริง">WRITE ECU FLASH (LOCKED)</button>
      <button class="btn btn-out" id="btn-read-ecu" type="button">READ / BACKUP ECU (.BIN)</button>
      <button class="btn btn-out" id="btn-save-dump" type="button" disabled>SAVE LAST DUMP (.BIN)</button>
      <button class="btn btn-out" id="btn-save-upload" type="button" disabled>SAVE UPLOADED FILE (.BIN)</button>
      <button class="btn btn-out-red" id="btn-recovery" type="button" disabled>RECOVERY (SAFE-SPEED)</button>
      <button class="btn btn-cy hide" id="btn-resume" type="button" disabled title="ทำต่อจากจุดที่เขียนล้ม (ไม่ลบ ECU ใหม่) ล็อกเหมือน WRITE จนกว่าจะทดสอบบนโต๊ะ">ทำต่อจากจุดที่ล้ม (LOCKED)</button>
      <button class="btn btn-out hide" id="btn-dismiss" type="button">ปิดรายการงาน</button>
      <button class="btn btn-out-red hide" id="btn-abort" type="button">ABORT</button>
    </div>

    <div class="term" id="term" aria-label="Terminal log"></div>
  </section>

</main>

<nav class="tabs" aria-label="Views">
  <button class="tab act" data-v="tele" type="button">
    <svg viewBox="0 0 24 24"><path d="M3 14a9 9 0 0 1 18 0"/><path d="M12 14l4-4"/><circle cx="12" cy="14" r="1.5"/></svg>TELEMETRY</button>
  <button class="tab" data-v="dtc" type="button">
    <svg viewBox="0 0 24 24"><path d="M12 3l9 16H3z"/><path d="M12 10v4M12 17h.01"/></svg>DTC CODES</button>
  <button class="tab" data-v="flash" type="button">
    <svg viewBox="0 0 24 24"><path d="M13 2L4 14h7l-1 8 9-12h-7z"/></svg>FLASHER</button>
  <button class="tab" data-v="health" type="button">
    <svg viewBox="0 0 24 24"><path d="M3 12h4l2-5 4 10 2-5h6"/></svg>HEALTH</button>
</nav>

<script>
/* =====================================================================
 * ECU_ADAPTER — the ONLY module that talks to the firmware.
 * Transport: REST polling (the firmware has no WebSocket endpoint).
 * Every request carries X-MotorBoy-App; token comes from
 * sessionStorage, or the Android bridge window.MotorBoyNative.token().
 *
 * To remap JSON keys: edit keyMap below (firmware key -> UI key).
 * To use another backend: implement an object with the same method
 * names and return the same shapes; the UI does not change.
 * ===================================================================== */
const ECU_ADAPTER = (() => {
  const TOKEN_KEY = 'mb.token';
  let token = '';
  // sessionStorage can throw on file:// or in privacy modes; fall back to memory only.
  const store = {
    get() { try { return sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; } },
    set(v) { try { sessionStorage.setItem(TOKEN_KEY, v); } catch (e) {} },
  };

  // No token in the URL (it would leak into history and bookmarks). The Android app supplies it
  // through the bridge; the session copy is only for an app shell that stores it.
  function initToken() {
    const native = window.MotorBoyNative && typeof MotorBoyNative.token === 'function' ? MotorBoyNative.token() : '';
    token = native || store.get();
    return token;
  }

  async function req(method, path, body) {
    const r = await fetch(path, { method, headers: { 'X-MotorBoy-App': token }, body });
    if (!r.ok) {
      let msg = 'HTTP ' + r.status;
      try { const j = await r.json(); if (j && j.error) msg = j.error; } catch (e) {}
      const err = new Error(msg); err.status = r.status; throw err;
    }
    return r.json();
  }

  return {
    name: 'rest',
    init: initToken,
    hasToken: () => !!token,
    headers: () => ({ 'X-MotorBoy-App': token }),
    // GET /api/status -> { link:{ecu,id,live,ok,err,rtt}, job:{kind,state,stage,pct,msg}, files:{...} }
    status: () => req('GET', '/api/status'),
    // GET /api/live?since=seq -> { ecu, seq, rpm, tps, bat, ect, o2, ign, inj, ... }
    live: (since) => req('GET', '/api/live?since=' + (since | 0)),
    // POST /api/connect (init K-Line), POST /api/livemode?on=1|0
    connect: () => req('POST', '/api/connect'),
    liveMode: (on) => req('POST', '/api/livemode?on=' + (on ? 1 : 0)),
    // GET /api/dtc -> { ok, codes:[{code, active}] }
    readDtc: () => req('GET', '/api/dtc'),
    clearDtc: () => req('POST', '/api/dtc/clear'),
    // POST /api/upload (multipart field "file") -> { ok, size, sizeKB }
    upload(file) { const fd = new FormData(); fd.append('file', file, 'upload.bin'); return req('POST', '/api/upload', fd); },
    // POST /api/checksum?mode=analyze|fix&algo=auto|16|32 -> { ok, size, sizeKB, sizeOk, valid, valid16, valid32, algo, fixed, stored }
    checksum: (mode, algo) => req('POST', '/api/checksum?mode=' + (mode === 'fix' ? 'fix' : 'analyze') + '&algo=' + (algo === '16' || algo === '32' ? algo : 'auto')),
    startFlash: (recovery) => req('POST', '/api/flash/start' + (recovery ? '?recovery=1' : '')),
    startDump: () => req('POST', '/api/dump/start'),
    abort: () => req('POST', '/api/abort'),
    // POST /api/flash/resume: continue a write that failed mid-way (no second erase). POST /api/job/dismiss: clear a finished job.
    resume: () => req('POST', '/api/flash/resume'),
    dismiss: () => req('POST', '/api/job/dismiss'),
    downloadPath: (which) => '/api/download?f=' + which,
    // firmware key -> UI key. Edit if livemap.json renames channels.
    keyMap: { rpm: 'rpm', tps: 'tps', bat: 'bat', ect: 'ect', o2: 'o2', ign: 'ign', inj: 'inj' },
  };
})();

/* =====================================================================
 * DEMO — offline simulator with the same method shapes as ECU_ADAPTER.
 * Used on file:// or after repeated link failures. Values are fake.
 * ===================================================================== */
// ล็อกปุ่มเขียน ECU จนกว่าจะทดสอบบนโต๊ะกับกล่องจริงผ่าน (README: การเขียน ECU จริงยังไม่ได้ยืนยันบนฮาร์ดแวร์)
const WRITE_LOCKED = true;
const DEMO = (() => {
  const t0 = Date.now();
  let connected = false, liveOn = false, file = null, checked = null;
  let job = { kind: 'none', state: 'idle', stage: '', pct: 0, done: 0, total: 0, msg: '' };
  let timer = null;
  let dumpDone = false;  // a finished READ/BACKUP stays on the box until the next read
  let dtcCodes = [{ code: 12, active: true }, { code: 37, active: false }];
  const KB_OK = [32, 48, 64, 96, 128, 192, 256, 384];
  const wait = (ms, v) => new Promise(r => setTimeout(() => r(v), ms));
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

  function runJob(kind, msg) {
    job = { kind, state: 'running', stage: 'simulate', pct: 0, done: 0, total: 100, msg };
    clearInterval(timer);
    timer = setInterval(() => {
      job.pct = clamp(job.pct + 4, 0, 100); job.done = job.pct;
      if (job.pct >= 100) {
        clearInterval(timer); job.state = 'done'; job.msg = 'SIMULATION: เสร็จ (ไม่มีการเขียน ECU จริง)';
        if (job.kind === 'dump') dumpDone = true;
      }
    }, 300);
  }

  return {
    name: 'demo',
    init: () => '',
    hasToken: () => true,
    status: () => wait(80, (() => {
      const mode = (job.state === 'running') ? ((job.kind === 'dump' || job.stage === 'info' || job.stage === 'backup') ? 'reading' : 'flash_session') : 'idle';
      return {
        link: { ecu: connected, id: connected ? '8E1A002C' : '', live: liveOn, ok: 1, err: 0, rtt: 42 },
        job: { ...job }, files: { upload: file ? file.size : 0, dump: dumpDone ? 1 : 0, backup: 0 },
        mode, allowed: boxAllowedList(mode),
      };
    })()),
    live: () => wait(40, (() => {
      const t = (Date.now() - t0) / 1000;
      const rpm = 1100 + 5200 * (0.5 + 0.5 * Math.sin(t / 2.4)) + 140 * Math.sin(t * 7);
      return {
        ecu: connected, seq: Math.floor(t * 4),
        rpm: connected ? Math.round(rpm) : 0,
        tps: connected ? clamp(Math.round(18 + 16 * (0.5 + 0.5 * Math.sin(t / 1.7))), 0, 100) : 0,
        bat: connected ? +(13.8 + 0.25 * Math.sin(t / 5)).toFixed(1) : 0,
        ect: connected ? Math.round(84 + 3 * Math.sin(t / 9)) : 0,
        o2: connected ? +(0.2 + 0.7 * (0.5 + 0.5 * Math.sin(t * 3))).toFixed(2) : 0,
        ign: connected ? +(12 + 14 * (0.5 + 0.5 * Math.sin(t / 3))).toFixed(1) : 0,
        inj: connected ? +(2 + 3 * (0.5 + 0.5 * Math.sin(t / 2))).toFixed(2) : 0,
      };
    })()),
    connect: () => wait(300, (connected = true, { ok: true })),
    liveMode: (on) => wait(50, (liveOn = !!on && connected, { ok: true })),
    readDtc: () => wait(200, { ok: true, codes: dtcCodes.map(c => ({ ...c })) }),
    clearDtc: () => wait(200, (dtcCodes = [], { ok: true })),
    upload: (f) => wait(200, (file = { name: f.name, size: f.size }, checked = null, { ok: true, size: f.size, sizeKB: Math.round(f.size / 1024) })),
    checksum: (mode, algo) => wait(200, (() => {
      const kb = Math.round(file.size / 1024);
      const sizeOk = KB_OK.includes(kb) && file.size % 1024 === 0;
      const broken = /bad|broken/i.test(file.name);
      // a fix is tied to the algorithm it was computed with, like the real file would be
      if (sizeOk && mode === 'fix' && broken) { file.fixedWith = algo === '32' ? '32' : '16'; }
      const want = algo === '32' ? '32' : '16';
      const valid = sizeOk && (!broken || file.fixedWith === want);
      const algoName = !valid ? 'none' : (want === '32' ? 'SUM32' : 'SUM16');
      return { ok: true, size: file.size, sizeKB: kb, sizeOk, valid,
        valid16: valid && want === '16', valid32: valid && want === '32',
        algo: algoName, fixed: !!file.fixedWith && valid, stored: valid ? 0x1234 : 0x9999 };
    })()),
    startFlash: () => wait(120, (runJob('flash', 'SIMULATION: จำลองการเขียน'), { ok: true })),
    startDump: () => wait(120, (runJob('dump', 'SIMULATION: จำลองการดูด'), { ok: true })),
    abort: () => wait(50, (clearInterval(timer), job.state = 'aborted', job.msg = 'ยกเลิกแล้ว', { ok: true })),
    resume: () => wait(120, (runJob('flash', 'SIMULATION: ทำต่อจากจุดที่ล้ม'), { ok: true })),
    dismiss: () => wait(20, (job.state = 'idle', job.msg = '', { ok: true })),
    downloadPath: (which) => '/api/download?f=' + which,
    keyMap: ECU_ADAPTER.keyMap,
  };
})();

/* =====================================================================
 * APP
 * ===================================================================== */
const $ = (id) => document.getElementById(id);
const S = {
  backend: ECU_ADAPTER, demo: false, view: 'tele', wantDump: false,
  status: null, live: null, seq: 0, connected: false,
  netFail: 0, lastJob: '', fileInfo: null, dtcRead: false,
  fileName: '', fileSize: 0, fileLoaded: false,
};
const LOCK_V = 12.2;

// Box mode table. C++ copy: include/box_mode.h (authoritative). In live mode the UI uses the list the firmware
// sends in /api/status.allowed. This JS copy is used only by the demo simulator. Keep rows and columns in sync.
// Columns: idle, reading, flash_session, write_failed, stuck, ota.
const BOX_MODES = ['idle', 'reading', 'flash_session', 'write_failed', 'stuck', 'ota'];
const BOX_TABLE = {
  status: [1, 1, 1, 1, 1, 1], map_get: [1, 1, 1, 1, 1, 1],
  connect: [1, 0, 0, 0, 1, 0], live: [1, 0, 0, 0, 0, 0],
  dtc_read: [1, 0, 0, 0, 0, 0], dtc_clear: [1, 0, 0, 0, 0, 0],
  checksum: [1, 1, 0, 1, 1, 0], checksum_fix: [1, 0, 0, 0, 0, 0],
  upload: [1, 0, 0, 0, 0, 0], map_set: [1, 0, 0, 0, 0, 0],
  dump_start: [1, 0, 0, 0, 0, 0], flash_start: [1, 0, 0, 0, 0, 0],
  flash_resume: [0, 0, 0, 1, 0, 0], abort: [0, 1, 0, 0, 0, 0],
  dismiss: [1, 0, 0, 0, 0, 0], download: [1, 0, 0, 1, 1, 0], ota: [1, 0, 0, 0, 0, 0],
};
function boxAllowedList(mode) {
  const col = BOX_MODES.indexOf(mode);
  return Object.keys(BOX_TABLE).filter(c => BOX_TABLE[c][col] === 1);
}
const BOX_MODE_TXT = {
  idle: 'พร้อม', reading: 'กำลังอ่าน ECU (ยกเลิกได้)', flash_session: 'กำลังแฟลช ECU (ห้ามสั่งอื่น)',
  write_failed: 'เขียนล้มกลางทาง (ทำต่อได้)', stuck: 'ECU อาจค้าง (ห้ามสั่งอื่น)', ota: 'กำลังอัปเดตเฟิร์มแวร์',
};
const GAUGE_LEN = 408.4;
const KB_OK = [32, 48, 64, 96, 128, 192, 256, 384];

function log(text, cls) {
  const t = $('term');
  const ts = new Date().toLocaleTimeString('en-GB');
  const span = document.createElement('span');
  span.className = cls || '';
  span.textContent = '[' + ts + '] ' + text + '\n';
  t.appendChild(span);
  t.scrollTop = t.scrollHeight;
}

function normalizeLive(raw) {
  const out = {};
  for (const [fw, ui] of Object.entries(S.backend.keyMap)) {
    out[ui] = typeof raw[fw] === 'number' ? raw[fw] : null;
  }
  out.ecu = !!raw.ecu;
  return out;
}

function setPill(state, text) {
  const p = $('pill');
  p.className = 'pill ' + state;
  $('pill-txt').textContent = text;
}

/* ---------- telemetry ---------- */
function renderLive() {
  const L = S.live;
  const on = S.connected && L && L.ecu;
  $('nosig').classList.toggle('show', !on);
  const fmt = (v, d) => (on && v != null) ? v.toFixed(d) : '--';
  const rpm = on && L.rpm != null ? Math.round(L.rpm) : null;
  $('rpm').textContent = rpm == null ? '----' : rpm.toLocaleString('en-US');
  $('garc').style.strokeDashoffset = String(GAUGE_LEN * (1 - clamp01((rpm || 0) / 14000)));
  $('ign').textContent = fmt(L && L.ign, 1);
  $('tps').innerHTML = (on && L.tps != null ? Math.round(L.tps) : '--') + '<small>%</small>';
  $('tps-b').style.width = (on && L.tps != null ? clamp01(L.tps / 100) * 100 : 0) + '%';
  $('ect').innerHTML = (on && L.ect != null ? Math.round(L.ect) : '--') + '<small>°C</small>';
  $('ect-b').style.width = (on && L.ect != null ? clamp01((L.ect - 40) / 90) * 100 : 0) + '%';
  $('bat').innerHTML = fmt(L && L.bat, 1) + '<small>V</small>';
  $('inj').innerHTML = fmt(L && L.inj, 2) + '<small>ms</small>';
  $('o2').innerHTML = fmt(L && L.o2, 2) + '<small>V O2</small>';
  updateSafety();
}
function clamp01(v) { return Math.max(0, Math.min(1, v)); }
function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }

/* ---------- DTC ---------- */
function renderDtc(r) {
  const list = $('dtc-list');
  list.innerHTML = '';
  const codes = (r && r.codes) || [];
  const active = codes.filter(c => c.active).length;
  $('dtc-count').textContent = String(active);
  $('dtc-count').classList.toggle('hot', active > 0);
  if (!codes.length) {
    list.appendChild(card('ok', 'dtc clean', 'CLEAN', 'grn', 'NO FAULTS', 'ไม่พบรหัสปัญหาในกล่อง ECU'));
  }
  for (const c of codes) {
    const cur = c.active;
    list.appendChild(card(cur ? 'crit' : 'warn', 'dtc ' + (cur ? 'current' : 'stored'),
      cur ? 'CURRENT' : 'STORED', cur ? 'red' : 'amb',
      'MIL ' + String(c.code).padStart(2, '0'), 'คำอธิบายยังไม่มีในตาราง'));
  }
  $('dtc-time').textContent = 'อ่านเมื่อ ' + new Date().toLocaleTimeString('en-GB');
  S.dtcRead = true;
  $('btn-clear').disabled = !(S.connected && S.dtcRead);
}
function card(cls, extra, badgeText, badgeCls, title, desc) {
  const d = document.createElement('div');
  d.className = 'card ' + cls + ' ' + (extra || '');
  d.innerHTML = '<div class="row"><div class="mono" style="font-weight:800;font-size:16px"></div><span class="badge"></span></div><div class="desc"></div>';
  d.querySelector('.mono').textContent = title;
  const b = d.querySelector('.badge'); b.textContent = badgeText; b.classList.add(badgeCls);
  d.querySelector('.desc').textContent = desc;
  return d;
}

/* ---------- flasher ---------- */
function batteryV() {
  return S.connected && S.live && S.live.ecu && S.live.bat != null ? S.live.bat : null;
}
function batterySafe() { const v = batteryV(); return v != null && v >= LOCK_V; }
function jobRunning() { return S.status && S.status.job && S.status.job.state === 'running'; }

function updateSafety() {
  // The box decides which commands are allowed now (status.allowed). No status yet = nothing is allowed.
  const can = (c) => !!(S.status && Array.isArray(S.status.allowed) && S.status.allowed.includes(c));
  const mt = S.status && S.status.mode;
  $('mode-txt').textContent = 'โหมดกล่อง: ' + (mt ? (BOX_MODE_TXT[mt] || mt) : 'ยังไม่ทราบ (ไม่มีสถานะจากกล่อง)');
  const v = batteryV();
  const safe = batterySafe();
  $('safe-card').classList.toggle('lock', !safe);
  $('safe-txt').className = 'big ' + (safe ? 'g' : 'r');
  $('safe-txt').textContent = v == null ? 'NO LIVE DATA' : (safe ? 'SAFE' : 'LOW BATT LOCK');
  $('safe-v').innerHTML = (v == null ? '--' : v.toFixed(1)) + '<small>V</small>';
  const fi = S.fileInfo;
  const busy = jobRunning() || (S.cmdBusy || 0) > 0;
  const ready = !!(fi && fi.sizeOk && fi.valid && S.connected && safe && !busy);
  $('btn-write').disabled = !ready || WRITE_LOCKED || !can('flash_start');
  // Resume writes the ECU too: same lock as WRITE. Shown only when the firmware reports a failed write that can continue.
  const jb = (S.status && S.status.job) || {};
  const canResume = !!jb.resumable && jb.state !== 'running';
  $('btn-resume').classList.toggle('hide', !canResume);
  $('btn-resume').disabled = !canResume || !S.connected || busy || WRITE_LOCKED || !safe || !can('flash_resume');
  const finished = ['done', 'failed', 'aborted'].includes(jb.state);
  $('btn-dismiss').classList.toggle('hide', !finished || canResume);
  $('btn-dismiss').disabled = busy || !can('dismiss');
  $('btn-read-ecu').disabled = !(S.connected && !busy && can('dump_start'));
  $('btn-read').disabled = !(S.connected && !busy && can('dtc_read'));
  $('file').disabled = busy || !can('upload');
  // RECOVERY writes the ECU, so it follows the same WRITE_LOCKED flag. It needs backup_orig.bin on the box.
  const files = (S.status && S.status.files) || {};
  $('btn-recovery').disabled = !(S.connected && !busy && !WRITE_LOCKED && files.backup > 0 && can('flash_start'));
  $('btn-save-dump').disabled = !(files.dump > 0 && !busy && can('download'));
  $('btn-save-upload').disabled = !(S.connected && S.fileLoaded && !busy && can('download'));
  $('btn-clear').disabled = !(S.connected && S.dtcRead && !busy && can('dtc_clear'));
  $('btn-scan').disabled = busy || !!scanTimer || !can('live');
  const fi2 = S.fileInfo;
  $('btn-ck').disabled = !S.fileLoaded || busy || !can('checksum');
  $('btn-ck').textContent = 'CHECK (' + (ckAlgo === 'auto' ? 'AUTO' : 'SUM' + ckAlgo) + ')';
  $('btn-fix').disabled = !(S.fileLoaded && fi2 && fi2.sizeOk && !fi2.valid) || busy || !can('checksum_fix');
}

function renderFile(name, size, info) {
  $('file-name').textContent = name;
  $('file-size').textContent = size.toLocaleString('en-US') + ' bytes';
  const b = $('file-badges');
  b.innerHTML = '';
  const add = (text, cls) => { const s = document.createElement('span'); s.className = 'chip ' + (cls || ''); s.textContent = text; b.appendChild(s); };
  if (info) {
    add(info.sizeKB + ' KB · ' + (info.sizeOk ? 'SIZE SUPPORTED' : 'SIZE NOT SUPPORTED'), info.sizeOk ? 'on' : '');
    add(info.valid ? 'CHECKSUM OK' + (info.algo ? ' · ' + info.algo : '') : 'CHECKSUM FAIL', info.valid ? 'on' : '');
  }
}

function renderJob(job) {
  if (!job) return;
  const pct = job.pct | 0;
  $('pct').textContent = pct + '%';
  $('pbar').style.width = pct + '%';
  $('stage').textContent = job.msg || job.stage || (job.state === 'idle' ? 'พร้อม' : job.state);
  const critical = (job.kind === 'flash' || job.kind === 'recovery') &&
    ['enter', 'erase', 'write', 'verify', 'finish'].includes(job.stage);
  const abortBtn = $('btn-abort');
  abortBtn.classList.toggle('hide', job.state !== 'running');
  abortBtn.disabled = critical || !(S.status && Array.isArray(S.status.allowed) && S.status.allowed.includes('abort'));
  abortBtn.textContent = critical ? 'ยกเลิกไม่ได้ (กำลังเขียน ECU)' : 'ABORT';
  const key = job.kind + ':' + job.state + ':' + job.msg;
  if (key !== S.lastJob && job.state !== 'idle') {
    S.lastJob = key;
    const cls = job.state === 'failed' ? 'e' : (job.state === 'done' ? 's' : (job.state === 'aborted' ? 'w' : ''));
    log(job.kind.toUpperCase() + ' ' + job.state + ' · ' + (job.msg || ''), cls);
    if (S.wantDump && job.kind === 'dump' && job.state !== 'running') {
      S.wantDump = false;
      if (job.state === 'done') downloadFile('dump').catch(() => {});
    }
  }
}

/* ---------- health (sensor check from live data) ----------
 * Pure function: samples = [{rpm,tps,bat,ect,o2,ign,inj}] (null = missing), link = counters at start/end.
 * Thresholds are DRAFT values (see docs/ECU_SPEC_TODO.md) and are not confirmed on a real ECU. */
function evaluateHealth(samples, link) {
  const col = (k) => samples.map(s => s[k]).filter(v => typeof v === 'number' && isFinite(v));
  const range = (a) => a.length ? Math.max(...a) - Math.min(...a) : 0;
  const mean = (a) => a.reduce((x, y) => x + y, 0) / a.length;
  const rpm = col('rpm'), rpmMax = rpm.length ? Math.max(...rpm) : 0, rpmRange = range(rpm);
  const running = rpmMax >= 500;
  const out = [];
  const add = (id, name, st, detail) => out.push({ id, name, st, detail });

  // K-Line link quality: error rate over the scan window
  const dOk = link.ok1 - link.ok0, dErr = link.err1 - link.err0, tot = dOk + dErr;
  if (tot < 5) add('link', 'การเชื่อมต่อ K-Line', 'wait', 'ตอบกลับน้อยเกินไป (' + tot + ') ประเมินไม่ได้');
  else {
    const rate = dErr / tot;
    add('link', 'การเชื่อมต่อ K-Line', rate > 0.3 ? 'bad' : rate > 0.1 ? 'warn' : 'ok',
      'ผิดพลาด ' + Math.round(rate * 100) + '% (' + dErr + '/' + tot + ')');
  }

  if (!rpm.length) add('rpm', 'สัญญาณ RPM', 'bad', 'ไม่มีค่า RPM จาก ECU');
  else add('rpm', 'สัญญาณ RPM', 'ok', 'สูงสุด ' + rpmMax.toLocaleString('en-US') + ' rpm');

  // Battery: thresholds from the draft spec (engine off vs running)
  const bat = col('bat');
  if (!bat.length) add('bat', 'แบตเตอรี่', 'bad', 'ไม่มีค่าแรงดัน');
  else {
    const v = mean(bat).toFixed(1);
    if (!running) {
      const st = mean(bat) < 11.0 ? 'bad' : mean(bat) < 11.8 ? 'warn' : 'ok';
      add('bat', 'แบตเตอรี่ (เครื่องดับ)', st, v + ' V · ' + (st === 'ok' ? 'ปกติ' : st === 'warn' ? 'เริ่มเสื่อม' : 'อ่อนมาก'));
    } else {
      const st = mean(bat) < 13.0 ? 'warn' : mean(bat) > 15.0 ? 'bad' : 'ok';
      add('bat', 'ระบบชาร์จ (เครื่องติด)', st, v + ' V · ' + (st === 'ok' ? 'ปกติ' : st === 'warn' ? 'ชาร์จต่ำ' : 'ชาร์จเกิน'));
    }
  }

  // TPS: the firmware reports % only, so the draft volt limits cannot be applied
  const tps = col('tps');
  if (!tps.length) add('tps', 'ลิ้นเร่ง (TPS)', 'bad', 'ไม่มีค่า TPS');
  else if (tps.some(v => v < 0 || v > 100)) add('tps', 'ลิ้นเร่ง (TPS)', 'bad', 'ค่าเกินช่วง 0–100 %');
  else if (rpmRange < 800) add('tps', 'ลิ้นเร่ง (TPS)', 'wait', 'RPM เปลี่ยนแค่ ' + rpmRange + ' (ต้อง ≥ 800) จึงตรวจการค้างไม่ได้');
  else if (range(tps) < 1) add('tps', 'ลิ้นเร่ง (TPS)', 'warn', 'นิ่งที่ ' + tps[0] + '% ขณะ RPM เปลี่ยน (อาจค้าง)');
  else add('tps', 'ลิ้นเร่ง (TPS)', 'ok', 'ช่วง ' + Math.min(...tps) + '–' + Math.max(...tps) + ' %');

  // ECT: only the extremes are flagged (a warm engine is normally steady)
  const ect = col('ect');
  if (!ect.length) add('ect', 'อุณหภูมิ (ECT)', 'bad', 'ไม่มีค่า ECT');
  else {
    const m = mean(ect);
    if (m <= -39 || m >= 125) add('ect', 'อุณหภูมิ (ECT)', 'bad', m.toFixed(0) + ' °C · ค่าสุดขอบ อาจวงจรขาดหรือลงกราวด์');
    else add('ect', 'อุณหภูมิ (ECT)', 'ok', m.toFixed(0) + ' °C');
  }

  // O2: must swing when warm and running
  const o2 = col('o2');
  if (!o2.length) add('o2', 'O2 sensor', 'bad', 'ไม่มีค่า O2');
  else if (o2.some(v => v < 0 || v > 1.2)) add('o2', 'O2 sensor', 'bad', 'ค่าเกินช่วง 0–1.2 V');
  else if (running && rpmMax >= 1200 && range(o2) < 0.05) add('o2', 'O2 sensor', 'warn', 'ไม่สวิงขณะเครื่องติด (อาจเสีย หรือยังไม่อุ่น)');
  else add('o2', 'O2 sensor', 'ok', 'ช่วง ' + Math.min(...o2).toFixed(2) + '–' + Math.max(...o2).toFixed(2) + ' V');

  // Ignition and injector: presence only
  const ign = col('ign'), inj = col('inj');
  add('ign', 'มุมจุดระเบิด (IGN)', ign.length ? 'ok' : 'warn', ign.length ? 'เฉลี่ย ' + mean(ign).toFixed(1) + '°' : 'ไม่มีค่า');
  add('inj', 'หัวฉีด (INJ)', inj.length ? 'ok' : 'warn', inj.length ? 'เฉลี่ย ' + mean(inj).toFixed(2) + ' ms' : 'ไม่มีค่า');

  // Not sent by the firmware
  add('iat', 'อุณหภูมิอากาศ (IAT)', 'wait', 'เฟิร์มแวร์ยังไม่ส่งค่า');
  add('map', 'ความดันท่อร่วม (MAP)', 'wait', 'เฟิร์มแวร์ยังไม่ส่งค่า');
  return out;
}

const HST = { ok: ['grn', 'OK'], warn: ['amb', 'DEGRADED'], bad: ['red', 'FAULT'], wait: ['cy', 'NO DATA'] };
let scanTimer = null, scanSamples = [], scanLink0 = null, scanStart = 0;

function renderHealth(results) {
  const cnt = { ok: 0, warn: 0, bad: 0, wait: 0 };
  results.forEach(r => cnt[r.st]++);
  $('health-sum').innerHTML = [
    ['ok', 'OK', 'grn'], ['warn', 'DEGRADED', 'amb'], ['bad', 'FAULT', 'red'], ['wait', 'NO DATA', 'cy'],
  ].map(([k, lbl, c]) => '<div style="color:var(--' + c + ')">' + cnt[k] + '<small>' + lbl + '</small></div>').join('');
  const list = $('health-list');
  list.innerHTML = '';
  for (const r of results) {
    const [c, lbl] = HST[r.st];
    const cls = r.st === 'ok' ? 'ok' : r.st === 'warn' ? 'warn' : r.st === 'bad' ? 'crit' : '';
    const d = document.createElement('div');
    d.className = 'card hcard ' + cls;
    d.innerHTML = '<div><div class="nm"></div><div class="det"></div></div><span class="badge"></span>';
    d.querySelector('.nm').textContent = r.name;
    d.querySelector('.det').textContent = r.detail;
    const b = d.querySelector('.badge'); b.textContent = lbl; b.classList.add(c);
    list.appendChild(d);
  }
}

function startHealthScan() {
  if (scanTimer) return;
  if (jobRunning() || (S.cmdBusy || 0) > 0) { log('HEALTH: รองานปัจจุบันให้จบก่อน', 'w'); return; }
  if (!S.connected || !S.live) {
    $('scan-txt').textContent = 'ต้องเชื่อมต่อ ECU ก่อน (แตะสถานะด้านบน)';
    log('HEALTH: ยังไม่ได้เชื่อมต่อ ECU', 'w');
    return;
  }
  scanSamples = [];
  scanLink0 = S.status && S.status.link ? { ok0: S.status.link.ok | 0, err0: S.status.link.err | 0 } : { ok0: 0, err0: 0 };
  scanStart = Date.now();
  $('scan-wrap').classList.remove('hide');
  $('btn-scan').disabled = true;
  log('HEALTH: เริ่มเก็บข้อมูล 10 วินาที', 'w');
  scanTimer = setInterval(() => {
    const el = Date.now() - scanStart;
    $('scan-bar').style.width = Math.min(100, el / 100) + '%';
    $('scan-txt').textContent = 'กำลังเก็บข้อมูล… ' + scanSamples.length + ' ตัวอย่าง';
    if (el >= 10000) finishHealthScan();
  }, 300);
}

async function finishHealthScan() {
  clearInterval(scanTimer); scanTimer = null;
  await pollStatus();
  const l = S.status && S.status.link ? S.status.link : {};
  const link = { ...scanLink0, ok1: l.ok | 0, err1: l.err | 0 };
  const res = evaluateHealth(scanSamples, link);
  renderHealth(res);
  const bad = res.filter(r => r.st === 'bad').length, warn = res.filter(r => r.st === 'warn').length;
  $('scan-txt').textContent = 'เสร็จ · ' + scanSamples.length + ' ตัวอย่าง · FAULT ' + bad + ' · DEGRADED ' + warn;
  $('scan-bar').style.width = '100%';
  $('btn-scan').disabled = false;
  log('HEALTH เสร็จ: FAULT ' + bad + ', DEGRADED ' + warn, bad ? 'e' : warn ? 'w' : 's');
}

/* ---------- checksum (firmware analyze/fix on the UPLOADED copy, never the ECU) ----------
 * Complement scheme: the big-endian word sum of the whole image must be 0 mod 2^16 (SUM16)
 * or 2^32 (SUM32). The check word sits at the end of the file: offset = size - word bytes.
 * Fix recomputes that word in the uploaded file only. */
let ckAlgo = 'auto';
function ckWidth(info) { return (info.algo === 'SUM32' || (info.algo === 'none' && ckAlgo === '32')) ? 4 : 2; }
function hex(v, w) { return v == null ? '--' : '0x' + Number(v).toString(16).toUpperCase().padStart(w, '0'); }

async function runChecksum(mode) {
  const c = await act(mode === 'fix' ? 'FIX' : 'CHECKSUM', () => S.backend.checksum(mode, ckAlgo));
  S.fileInfo = { size: c.size, sizeKB: c.sizeKB, sizeOk: !!c.sizeOk, valid: !!c.valid, valid16: !!c.valid16,
    valid32: !!c.valid32, algo: c.algo || 'none', fixed: !!c.fixed, stored: c.stored };
  renderFile(S.fileName, S.fileSize, S.fileInfo);
  renderChecksum(S.fileInfo);
  const i = S.fileInfo;
  log((mode === 'fix' ? 'FIX ' : 'CHECKSUM ') + (ckAlgo === 'auto' ? 'AUTO' : 'SUM' + ckAlgo) + ' · ' +
    (!i.sizeOk ? 'ขนาดไม่รองรับ' : i.valid ? (i.fixed ? 'แก้แล้ว ผ่าน' : 'ผ่าน ' + i.algo) : 'ไม่ผ่าน'),
    !i.sizeOk ? 'e' : i.valid ? 's' : 'w');
  updateSafety();
  return i;
}

function renderChecksum(info) {
  const badge = $('ck-badge'), note = $('ck-note');
  if (!info) {
    badge.className = 'badge cy'; badge.textContent = 'ยังไม่ตรวจ';
    $('ck-off').textContent = '--'; $('ck-stored').textContent = '--';
    $('ck-v16').textContent = '--'; $('ck-v32').textContent = '--';
    note.textContent = 'เลือกไฟล์ .bin ก่อน';
    return;
  }
  const w = ckWidth(info);
  let cls = 'red', label = 'FAIL';
  if (!info.sizeOk) { cls = 'amb'; label = 'SIZE ?'; }
  else if (info.fixed) { cls = 'cy'; label = 'FIXED'; }
  else if (info.valid) { cls = 'grn'; label = 'OK · ' + info.algo; }
  badge.className = 'badge ' + cls; badge.textContent = label;
  $('ck-off').textContent = info.sizeOk ? hex(info.size - w, 6) : '--';
  $('ck-stored').textContent = info.sizeOk ? hex(info.stored, w * 2) : '--';
  $('ck-v16').textContent = info.sizeOk ? (info.valid16 ? 'PASS' : 'FAIL') : '--';
  $('ck-v32').textContent = info.sizeOk ? (info.valid32 ? 'PASS' : 'FAIL') : '--';
  note.textContent = !info.sizeOk ? 'ขนาดไฟล์ไม่รองรับ จึงตรวจและแก้ไม่ได้'
    : info.fixed ? 'แก้ค่า checksum ในไฟล์ที่อัปโหลดแล้ว และตรวจซ้ำผ่าน (ยังไม่ได้เขียนลง ECU)'
    : info.valid ? 'Checksum ผ่านแล้ว ไม่ต้องแก้'
    : 'Checksum ไม่ผ่าน กด FIX เพื่อคำนวณค่าที่ offset ท้ายไฟล์ใหม่ (แก้เฉพาะไฟล์ที่อัปโหลด)';
}

/* ---------- ECU profile (Android app only) ----------
 * Every new ECM ID seen while connected is recorded automatically (seen counter, size, time),
 * so real connections are never thrown away. The user can name the car; the name is stored with the same row.
 * Matching: same ECM ID + same file size = strongest; same ECM ID only = weaker. checksumOffset is shown when known. */
let profKey = '';
let profLast = null;  // last status seen by profileRender (used by the save button)
let profMatch = null; // last match result (profile row, ecuCode, checksumOffset)
function profBridge(fn, ...args) {
  try { return JSON.parse(window.MotorBoyNative[fn](...args)); } catch (e) { return null; }
}
function profileRender(s) {
  const card = $('prof-card');
  if (!card || card.classList.contains('hide')) return;
  profLast = s;
  const l = s.link || {}, f = s.files || {};
  const ecm = l.id || '';
  const size = f.dump > 0 ? f.dump : (f.upload > 0 ? f.upload : 0);
  $('prof-ecm').textContent = ecm ? ecm.match(/.{1,2}/g).join(' ') : '—';
  $('prof-size').textContent = size ? (size / 1024) + ' KB' : 'ยังไม่มีไฟล์';
  $('btn-prof-save').disabled = !ecm;
  if (!ecm) { $('prof-match').textContent = 'เชื่อมต่อ ECU เพื่อจับคู่โปรไฟล์'; return; }
  const key = ecm + '|' + size;
  if (l.ecu && key !== profKey) {
    profKey = key;
    profBridge('profileLearn', ecm, String(size), '', '', '');
  }
  const m = profBridge('profileMatch', ecm, String(size)) || { confidence: 'none' };
  profMatch = m;
  const p = m.profile;
  const nx = window.MotorBoyNative.dumpNext(ecm);
  $('prof-next').textContent = 'ไฟล์ dump ถัดไป: ' + nx + (nx === 'read0' ? ' (ก่อนซ่อม)' : ' (หลังซ่อม)');
  if (!p) {
    $('prof-match').textContent = 'ยังไม่รู้จักรุ่นนี้ · ระบบเก็บ ECM ID นี้ไว้แล้ว ใส่ชื่อรุ่นแล้วกดบันทึก';
  } else {
    const how = m.confidence === 'size' ? 'ตรงทั้ง ECM และขนาดไฟล์' : 'ตรงเฉพาะ ECM (ขนาดไฟล์ยังไม่ตรง)';
    const off = (p.checksumOffset === null || p.checksumOffset === undefined) ? 'ยังไม่ทราบ' : p.checksumOffset;
    $('prof-match').textContent = how + ' · รุ่น: ' + (p.model || '—') + ' · ปี: ' + (p.year || '—') +
      ' · รหัสกล่อง: ' + (p.ecuCode || '—') + ' · Checksum offset: ' + off + ' · เคยเชื่อมต่อ ' + (p.seen || 0) + ' ครั้ง';
  }
}
function initNativeProfile() {
  $('prof-card').classList.remove('hide');
  $('btn-prof-save').addEventListener('click', () => {
    const ecm = (profLast && profLast.link && profLast.link.id) || '';
    if (!ecm) return;
    const f = (profLast && profLast.files) || {};
    const size = f.dump > 0 ? f.dump : (f.upload > 0 ? f.upload : 0);
    const r = profBridge('profileLearn', ecm, String(size), $('prof-model').value, $('prof-year').value, $('prof-code').value);
    $('prof-msg').textContent = (r && !r.error) ? 'บันทึกแล้ว · เคยเชื่อมต่อ ' + (r.seen || 0) + ' ครั้ง' : 'บันทึกไม่สำเร็จ ' + ((r && r.error) || '');
    profKey = '';  // re-match on the next poll
  });
  $('btn-prof-reset').addEventListener('click', () => {
    const ecm = (profLast && profLast.link && profLast.link.id) || '';
    if (!ecm) return;
    window.MotorBoyNative.dumpReset(ecm);
    $('prof-msg').textContent = 'เริ่มรอบใหม่แล้ว ไฟล์ถัดไปเป็น read0';
    profKey = '';
  });
  $('btn-prof-export').addEventListener('click', () => {
    const where = window.MotorBoyNative.profileExport();
    $('prof-msg').textContent = where && !where.startsWith('error') ? 'ส่งออกแล้ว: ' + where : 'ส่งออกไม่สำเร็จ ' + where;
  });
}

/* ---------- OTA (Android app only; the APK provides window.MotorBoyNative) ----------
 * The APK calls window.MOTORBOY.PROJECT.GARAGE.nativeEvent('ota', json) for progress. */
let otaTimer = null;
function otaInfo() {
  try { return JSON.parse(window.MotorBoyNative.otaInfo()); } catch (e) { return null; }
}
/* Version picker: the server keeps the newest 5 releases; any of them can be installed.
 * Installing an older one is a downgrade and may not match settings written by a newer build. */
function otaVersionChanged() {
  const sel = $('ota-ver');
  const v = sel.value;
  const cur = otaInfo() ? otaInfo().version : '';
  const older = !!v && !!cur && v !== cur && otaIsOlder(v, cur);
  $('ota-warn').textContent = older ? 'ย้อนกลับเป็น ' + v + ' (เวอร์ชันเก่ากว่าที่ติดตั้งอยู่) การตั้งค่าที่เขียนด้วยเวอร์ชันใหม่อาจใช้ไม่ได้' : '';
  $('btn-ota-get').disabled = !v || S.otaRunning || jobRunning();
}
function otaIsOlder(a, b) {
  const x = (a.match(/\d+/g) || []).map(Number), y = (b.match(/\d+/g) || []).map(Number);
  for (let i = 0; i < Math.max(x.length, y.length); i++) {
    const d = (x[i] || 0) - (y[i] || 0);
    if (d) return d < 0;
  }
  return false;
}
function otaRender(i) {
  if (!i) return;
  const parts = [];
  if (!i.enabled) parts.push('ยังไม่ได้ตั้งค่า URL อัปเดต (MB_OTA_URL)');
  else if (i.version) parts.push('เวอร์ชันที่ติดตั้ง: ' + i.version);
  if (i.updateAvailable) parts.push('มีเวอร์ชันใหม่: ' + i.latest);
  if (i.fwReady) parts.push('Firmware พร้อม');
  if (i.fsReady) parts.push('UI พร้อม');
  $('ota-note').textContent = parts.join(' · ') || 'ยังไม่มีไฟล์อัปเดต';
  $('btn-ota-check').disabled = !i.enabled || S.otaRunning;
  // rebuild the version list only when it changes, so the user's selection is kept
  const sel = $('ota-ver');
  const list = (i.versions || []).join('|');
  if (sel.dataset.list !== list) {
    sel.dataset.list = list;
    sel.innerHTML = '';
    (i.versions || []).forEach(v => {
      const o = document.createElement('option');
      o.value = v;
      o.textContent = v + (v === i.version ? ' (ติดตั้งอยู่)' : v === i.latest ? ' (ล่าสุด)' : '');
      sel.appendChild(o);
    });
    if (i.version && (i.versions || []).includes(i.version)) sel.value = i.version;
    otaVersionChanged();
  }
  $('btn-ota-push').disabled = !(i.fwReady || i.fsReady) || S.otaRunning || jobRunning();
}
function onOtaEvent(e) {
  if (!e) return;
  if (e.phase === 'error' || e.phase === 'done') {
    S.otaRunning = false;
    $('ota-prog').textContent = (e.phase === 'done' ? 'เสร็จ · ' : 'ผิดพลาด · ') + (e.msg || '');
    log('OTA ' + e.phase + ' · ' + (e.msg || ''), e.phase === 'done' ? 's' : 'e');
    vibrate(e.phase === 'done' ? '60' : '200,100,200');
  } else {
    S.otaRunning = true;
    $('ota-prog').textContent = (e.msg || e.phase) + (e.pct != null ? ' · ' + e.pct + '%' : '');
  }
  otaRender(otaInfo());
}
function initNativeOta() {
  $('ota-card').classList.remove('hide');
  otaRender(otaInfo());
  $('btn-ota-check').addEventListener('click', () => {
    log('OTA: ตรวจไฟล์อัปเดต', 'w'); window.MotorBoyNative.otaCheck(); otaRender(otaInfo());
  });
  $('ota-ver').addEventListener('change', otaVersionChanged);
  $('btn-ota-get').addEventListener('click', () => {
    const v = $('ota-ver').value;
    if (!v) return;
    const cur = (otaInfo() || {}).version || '';
    const msg = otaIsOlder(v, cur)
      ? 'ย้อนกลับไป ' + v + '? (เวอร์ชันเก่ากว่าที่ติดตั้งอยู่)'
      : 'ดาวน์โหลดเวอร์ชัน ' + v + '?';
    if (!confirm(msg)) return;
    S.otaRunning = true; log('OTA: ดาวน์โหลด ' + v, 'w');
    window.MotorBoyNative.otaCheckVersion(v); otaRender(otaInfo());
  });
  $('btn-ota-push').addEventListener('click', () => {
    if (!confirm('ส่งอัปเดตเข้า ECU ตอนนี้? ห้ามปิดสวิตช์กุญแจระหว่างอัปเดต')) return;
    S.otaRunning = true; log('OTA: ส่งอัปเดตเข้า ECU', 'w'); window.MotorBoyNative.otaPush(); otaRender(otaInfo());
  });
  // refresh the OTA card state every few seconds (files can arrive while the page is open)
  otaTimer = setInterval(() => otaRender(otaInfo()), 4000);
}
window.MOTORBOY = window.MOTORBOY || {};
window.MOTORBOY.PROJECT = window.MOTORBOY.PROJECT || {};
window.MOTORBOY.PROJECT.GARAGE = window.MOTORBOY.PROJECT.GARAGE || {};
window.MOTORBOY.PROJECT.GARAGE.nativeEvent = function (type, payload) {
  let p = payload;
  if (typeof p === 'string') { try { p = JSON.parse(p); } catch (e) { p = { msg: p }; } }
  if (type === 'ota') onOtaEvent(p);
};

/* ---------- actions ---------- */
// Every command goes through act(). The command buttons lock as soon as it is sent (cmdBusy),
// not one second later when the status poll sees the job, so a double tap cannot send a second command.
async function act(label, fn) {
  S.cmdBusy = (S.cmdBusy || 0) + 1; updateSafety();
  try {
    const r = await fn();
    if (r && r.ok === false) throw new Error(r.error || 'failed');
    return r;
  } catch (e) {
    log(label + ' ล้มเหลว: ' + e.message, 'e');
    throw e;
  } finally {
    S.cmdBusy = Math.max(0, (S.cmdBusy || 1) - 1); updateSafety();
  }
}

async function connectEcu() {
  try {
    await act('CONNECT', () => S.backend.connect());
    await act('LIVE', () => S.backend.liveMode(true));
    log('เชื่อมต่อ ECU แล้ว', 's');
  } catch (e) {}
}

// Dump file name rule (profiles/README.md): read0_<ECU>_<ECM ID>_<CS offset>.bin, read0 first, then read1.
function dumpFileName() {
  const ecm = (profLast && profLast.link && profLast.link.id) || '';
  if (!ecm || !window.MotorBoyNative || typeof MotorBoyNative.dumpName !== 'function') return '';
  const code = $('prof-code').value || (profMatch && profMatch.profile && profMatch.profile.ecuCode) || '';
  const off = profMatch && profMatch.profile ? profMatch.profile.checksumOffset : null;
  return MotorBoyNative.dumpName(ecm, code, off === null || off === undefined ? '' : String(off)) || '';
}

async function downloadFile(which) {
  const path = S.backend.downloadPath(which);
  let name = 'motorboy_' + which + '.bin';
  if (which === 'dump') name = dumpFileName() || name;
  if (window.MotorBoyNative && typeof MotorBoyNative.download === 'function' && !S.demo) {
    MotorBoyNative.download(path, name);
    log('ส่งคำสั่งบันทึก ' + name + ' ไปยังแอป', 's');
    return;
  }
  if (S.demo) { log('DEMO: ไม่มีไฟล์จริงให้ดาวน์โหลด', 'w'); return; }
  const r = await fetch(path, { headers: S.backend === DEMO ? {} : ECU_ADAPTER.headers() });
  if (!r.ok) throw new Error('HTTP ' + r.status);
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement('a'); a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
  log('ดาวน์โหลด ' + name + ' แล้ว', 's');
}

/* ---------- loops ---------- */
async function pollStatus() {
  try {
    const s = await S.backend.status();
    S.netFail = 0;
    S.status = s;
    S.connected = !!(s.link && s.link.ecu);
    $('ecu-id').textContent = (s.link && s.link.id) ? s.link.id.match(/.{1,2}/g).join(' ') : '—';
    if (!S.demo) {
      setPill(S.connected ? 'on' : 'wait', S.connected ? 'ECU ONLINE' : 'ECU OFFLINE · แตะเพื่อเชื่อม');
    }
    renderJob(s.job);
    updateSafety();
    profileRender(s);
  } catch (e) {
    if (e.status === 401 || e.status === 403) {
      setPill('off', 'TOKEN ไม่ถูกต้อง');
      return;
    }
    // A static preview (e.g. `python3 -m http.server`) has no /api/status. Show that plainly;
    // demo data is only used when asked for explicitly (?demo=1) or from file://.
    if (e.status === 404) { setPill('off', 'ไม่พบ API ของเฟิร์มแวร์ (404)'); return; }
    // fetch() network failures are TypeErrors; check by name so it works across realms too
    if ((e instanceof TypeError || (e && e.name === 'TypeError')) && !S.demo) {
      S.netFail++;
      setPill('wait', 'NO LINK (' + S.netFail + ')');
      if (S.netFail >= 3) setPill('off', 'ไม่ตอบสนอง · ตรวจการเชื่อมต่อกับ ESP8266');
    }
  }
}

async function pollLive() {
  if (!S.connected && !S.demo) return;
  try {
    const raw = await S.backend.live(S.seq);
    S.seq = raw.seq || S.seq;
    S.live = normalizeLive(raw);
    S.live.ecu = !!raw.ecu;
    renderLive();
    if (scanTimer && S.connected) scanSamples.push({ ...S.live });
  } catch (e) { /* keep last values; status loop reports link state */ }
}

function startDemoMode() {
  if (S.demo) return;
  S.demo = true;
  S.backend = DEMO;
  S.netFail = 0;
  setPill('demo', 'DEMO · ข้อมูลจำลอง');
  log('เข้าสู่โหมด DEMO (ไม่มี ECU จริง)', 'w');
}

/* ---------- wiring ---------- */
function setView(v) {
  S.view = v;
  ['tele', 'dtc', 'flash', 'health'].forEach(k => $('v-' + k).classList.toggle('hide', k !== v));
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('act', t.dataset.v === v));
  window.scrollTo({ top: 0 });
}

function vibrate(p) {
  if (window.MotorBoyNative && typeof MotorBoyNative.vibrate === 'function') MotorBoyNative.vibrate(p);
  else if (navigator.vibrate) navigator.vibrate(p.split(',').map(Number));
}

function init() {
  const tok = ECU_ADAPTER.init();
  const hasNative = !!(window.MotorBoyNative);
  log('MotorBoy DocTor S.1 · K-Line ECU · ' + (hasNative ? 'เปิดในแอป' : 'เปิดในเบราว์เซอร์'));

  if (location.protocol === 'file:' || new URLSearchParams(location.search).get('demo') === '1') { startDemoMode(); }
  if (window.MotorBoyNative) { initNativeOta(); initNativeProfile(); }
  else if (!tok && !hasNative) log('ไม่พบ token: หน้านี้ใช้ได้เฉพาะในแอป MotorBoy', 'w');

  document.querySelectorAll('.tab').forEach(t => t.addEventListener('click', () => setView(t.dataset.v)));
  $('pill').addEventListener('click', () => {
    const canConnect = !!(S.status && Array.isArray(S.status.allowed) && S.status.allowed.includes('connect'));
    if (!S.connected && canConnect && !jobRunning() && !(S.cmdBusy > 0)) connectEcu();
  });

  $('btn-read').addEventListener('click', async () => {
    try { renderDtc(await act('READ DTC', () => S.backend.readDtc())); } catch (e) {}
  });
  $('btn-clear').addEventListener('click', async () => {
    if (!confirm('ยืนยันลบโค้ดปัญหาทั้งหมด?')) return;
    try {
      await act('CLEAR DTC', () => S.backend.clearDtc());
      vibrate('60,80,60');
      log('ลบ DTC แล้ว', 's');
      renderDtc(await act('READ DTC', () => S.backend.readDtc()));
    } catch (e) {}
  });

  const pick = async (f) => {
    if (!f) return;
    if (!/\.bin$/i.test(f.name)) { log('ไฟล์ต้องเป็น .bin', 'e'); return; }
    try {
      S.fileName = f.name; S.fileSize = f.size; S.fileLoaded = false; S.fileInfo = null;
      renderFile(f.name, f.size, null);
      renderChecksum(null);
      log('อัปโหลด ' + f.name + ' (' + f.size + ' bytes)');
      await act('UPLOAD', () => S.backend.upload(f));
      S.fileLoaded = true;
      await runChecksum('analyze');
    } catch (e) { S.fileLoaded = false; S.fileInfo = null; renderChecksum(null); updateSafety(); }
  };
  $('file').addEventListener('change', (e) => pick(e.target.files[0]));
  document.querySelectorAll('.seg-b').forEach(b => b.addEventListener('click', async () => {
    ckAlgo = b.dataset.algo;
    document.querySelectorAll('.seg-b').forEach(x => x.classList.toggle('act', x === b));
    if (S.fileLoaded) { try { await runChecksum('analyze'); } catch (e) {} }
    else updateSafety();
  }));
  $('btn-ck').addEventListener('click', async () => { try { await runChecksum('analyze'); } catch (e) {} });
  $('btn-fix').addEventListener('click', async () => {
    if (!confirm('FIX จะแก้ค่า checksum ในไฟล์ .bin ที่อัปโหลดบนอุปกรณ์ (ไม่ได้เขียนลง ECU) ยืนยัน?')) return;
    try { await runChecksum('fix'); } catch (e) {}
  });
  const drop = $('drop');
  ['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', (e) => pick(e.dataTransfer.files[0]));

  $('btn-write').addEventListener('click', async () => {
    if (WRITE_LOCKED) { log('การเขียน ECU ถูกล็อกไว้ (ยังไม่ทดสอบบนโต๊ะ)', 'w'); return; }
    if (!confirm('ห้ามปิดสวิตช์กุญแจระหว่างแฟลช! ยืนยันเขียนไฟล์ลง ECU?')) return;
    try {
      await act('WRITE', () => S.backend.startFlash(false));
      log('เริ่มเขียน ECU (ห้ามปิดสวิตช์กุญแจ)', 'w');
      pollStatus();  // show the new job now, not on the next 1 s tick
    } catch (e) {}
  });
  $('btn-read-ecu').addEventListener('click', async () => {
    try {
      await act('READ', () => S.backend.startDump());
      S.wantDump = true;
      log('เริ่มดูดไฟล์ ECU', 'w');
      pollStatus();
    } catch (e) {}
  });
  $('btn-save-upload').addEventListener('click', async () => {
    try { await downloadFile('upload'); } catch (e) { log('บันทึกไฟล์ล้มเหลว: ' + e.message, 'e'); }
  });
  $('btn-save-dump').addEventListener('click', async () => {
    try { await downloadFile('dump'); } catch (e) { log('บันทึกไฟล์ dump ล้มเหลว: ' + e.message, 'e'); }
  });
  $('btn-recovery').addEventListener('click', async () => {
    if (WRITE_LOCKED) { log('กู้ชีพกล่องถูกล็อก (การเขียน ECU ยังไม่ได้ทดสอบบนโต๊ะ)', 'w'); return; }
    if (!confirm('เริ่มกู้ชีพกล่อง (Safe-Speed)? ห้ามปิดสวิตช์กุญแจระหว่างทำงาน')) return;
    try {
      await act('RECOVERY', () => S.backend.startFlash(true));
      log('เริ่มกู้ชีพกล่อง (Safe-Speed)', 'w');
      pollStatus();
    } catch (e) {}
  });
  $('btn-resume').addEventListener('click', async () => {
    if (WRITE_LOCKED) { log('การทำต่อถูกล็อก (การเขียน ECU ยังไม่ได้ทดสอบบนโต๊ะ)', 'w'); return; }
    if (!confirm('ทำต่อจากจุดที่เขียนล้ม? ห้ามปิดสวิตช์กุญแจระหว่างทำงาน (ไม่ลบ ECU ใหม่)')) return;
    try {
      await act('RESUME', () => S.backend.resume());
      log('ทำต่อจากจุดที่เขียนล้ม (ห้ามปิดสวิตช์กุญแจ)', 'w');
      pollStatus();
    } catch (e) {}
  });
  $('btn-dismiss').addEventListener('click', async () => {
    try { await act('DISMISS', () => S.backend.dismiss()); pollStatus(); } catch (e) {}
  });
  $('btn-scan').addEventListener('click', startHealthScan);
  $('btn-abort').addEventListener('click', async () => {
    if (!confirm('ยกเลิกงานที่กำลังทำอยู่? (ถ้า ECU อยู่ในโหมดแฟลชอาจต้องปิด-เปิดกุญแจใหม่)')) return;
    try { await act('ABORT', () => S.backend.abort()); pollStatus(); } catch (e) {}
  });

  setInterval(pollStatus, 1000);
  setInterval(pollLive, 300);
  pollStatus();
  updateSafety();
  renderLive();
}

document.addEventListener('DOMContentLoaded', init);
</script>
</body>
</html>
''',
    'tools/make_ota_manifest.py': r'''#!/usr/bin/env python3
"""Create the OTA manifest.json consumed by the MotorBoy Android app.

Usage:
  python make_ota_manifest.py --version 4.1.1 --base-url https://example.org/motorboy \
      --firmware firmware.bin --filesystem littlefs.bin --out manifest.json

Upload manifest.json + the .bin files to --base-url, then build the Android app
with MB_OTA_URL=<base-url>/manifest.json (gradle.properties).
"""
import argparse
import hashlib
import json
import os
import sys


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True)
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--firmware")
    ap.add_argument("--filesystem")
    ap.add_argument("--out", default="manifest.json")
    a = ap.parse_args()
    if not a.firmware and not a.filesystem:
        sys.exit("need --firmware and/or --filesystem")
    base = a.base_url.rstrip("/")
    mf = {"version": a.version}
    for key, path in (("firmware", a.firmware), ("filesystem", a.filesystem)):
        if path:
            mf[key] = {"url": base + "/" + os.path.basename(path), "sha256": sha256(path)}
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(mf, f, indent=2)
    print("wrote", a.out)


if __name__ == "__main__":
    main()
''',
    'tools/publish_demo.py': r'''#!/usr/bin/env python3
"""Publish the demo firmware into the repository for OTA tests with the MotorBoy app.

Reads MOTORBOY_VERSION from the [env:nodemcuv2_demo] section of platformio.ini, copies
.pio/build/nodemcuv2_demo/{firmware.bin,littlefs.bin} into firmware/demo/releases/<version>/,
records the release in firmware/demo/releases.json and writes firmware/demo/manifest.json.

Retention: only the newest KEEP_RELEASES versions are kept. Older release folders are
deleted from the working tree on every publish; the CI commit step (git add firmware/demo)
then removes them from the repository. The manifest lists the kept versions so the app can
also install an older one (downgrade) or roll back after an upgrade.

Guard: the app skips a manifest whose version it already has, so a change under the same
version would never reach the phone. The guard compares a SOURCE fingerprint (firmware src,
include, data and platformio.ini without the version line), not the compiled binary: the
binary is not guaranteed to be byte-identical between CI runs, so a binary compare refused
rebuilds of unchanged source. Same version + same source = nothing to publish (exit 0).
Same version + changed source = refuse until MOTORBOY_VERSION is bumped.

    python3 tools/publish_demo.py --base-url https://raw.githubusercontent.com/OWNER/REPO/BRANCH/firmware/demo
"""
import argparse
import filecmp
import json
import os
import re
import shutil
import sys
import hashlib
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
FW = os.path.join(ROOT, "ecu_src", "ESP8266_Firmware")
BUILD = os.path.join(FW, ".pio", "build", "nodemcuv2_demo")
OUT = os.path.join(ROOT, "firmware", "demo")
RELEASES = os.path.join(OUT, "releases")
HISTORY = os.path.join(OUT, "releases.json")
KEEP_RELEASES = 5


def demo_version():
    txt = open(os.path.join(FW, "platformio.ini"), encoding="utf-8").read()
    sec = re.search(r"^\[env:nodemcuv2_demo\]([\s\S]*?)(?=^\[|\Z)", txt, re.M)
    if not sec:
        sys.exit("platformio.ini has no [env:nodemcuv2_demo]")
    m = re.search(r'MOTORBOY_VERSION=\\"([^\\"]+)\\"', sec.group(1))
    if not m:
        sys.exit("MOTORBOY_VERSION not found in [env:nodemcuv2_demo]")
    return m.group(1)


def source_fingerprint():
    """sha256 over the firmware inputs that affect the sketch and the LittleFS image."""
    h = hashlib.sha256()
    for sub in ("src", "include", "data", "lib"):
        base = os.path.join(FW, sub)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames.sort()
            for name in sorted(filenames):
                p = os.path.join(dirpath, name)
                h.update(os.path.relpath(p, FW).replace(os.sep, "/").encode("utf-8") + b"\0")
                with open(p, "rb") as f:
                    h.update(f.read())
                h.update(b"\0")
    ini = open(os.path.join(FW, "platformio.ini"), encoding="utf-8").read()
    ini = "\n".join(l for l in ini.split("\n") if "MOTORBOY_VERSION" not in l)  # version bumps do not change the source
    h.update(b"platformio.ini\0" + ini.encode("utf-8"))
    return h.hexdigest()


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def legacy_layout():
    """Old layout: firmware/demo/{manifest.json,firmware.bin,littlefs.bin} with no releases.json.
    Returns (version, firmware_path, filesystem_path) or None. Reads only; never moves files."""
    if os.path.isfile(HISTORY):
        return None
    old_mf = os.path.join(OUT, "manifest.json")
    old_fw = os.path.join(OUT, "firmware.bin")
    if os.path.isfile(old_mf) and os.path.isfile(old_fw):
        ver = json.load(open(old_mf, encoding="utf-8"))["version"]
        return ver, old_fw, os.path.join(OUT, "littlefs.bin")
    return None


def adopt_legacy(ver, fw_path, fs_path):
    """Move the old top-level binaries into releases/<version>/ and record them."""
    d = os.path.join(RELEASES, ver)
    os.makedirs(d, exist_ok=True)
    shutil.move(fw_path, os.path.join(d, "firmware.bin"))
    if os.path.isfile(fs_path):
        shutil.move(fs_path, os.path.join(d, "littlefs.bin"))
    for name in ("manifest.json",):
        p = os.path.join(OUT, name)
        if os.path.isfile(p):
            os.remove(p)
    return [{"version": ver, "published": None}]


def load_history():
    if os.path.isfile(HISTORY):
        return json.load(open(HISTORY, encoding="utf-8"))
    return []


def entry_for(ver, base):
    d = os.path.join(RELEASES, ver)
    out = {"version": ver}
    for key, name in (("firmware", "firmware.bin"), ("filesystem", "littlefs.bin")):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            out[key] = {"url": "%s/releases/%s/%s" % (base, ver, name), "sha256": sha256(p)}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", required=True)
    a = ap.parse_args()
    base = a.base_url.rstrip("/")

    fw_bin = os.path.join(BUILD, "firmware.bin")
    fs_bin = os.path.join(BUILD, "littlefs.bin")
    for p in (fw_bin, fs_bin):
        if not os.path.isfile(p):
            sys.exit("missing build output: %s (run pio first)" % p)

    version = demo_version()
    # Check everything before touching any file, so a refusal leaves the repo unchanged.
    legacy = legacy_layout()
    history = load_history()
    cur_dir = os.path.join(RELEASES, version)
    fp = source_fingerprint()
    entry = next((h for h in history if h["version"] == version), None)
    if entry is None and legacy and legacy[0] == version:
        entry = {"version": version, "published": None}
    if entry is not None:
        if "source" in entry:
            if entry["source"] != fp:
                sys.exit("firmware source changed but version is still %s: bump MOTORBOY_VERSION in platformio.ini" % version)
            print("demo firmware %s already published from the same source; nothing to do" % version)
            return
        # Release published before the source fingerprint existed: compare the stored images.
        stored = {"firmware.bin": os.path.join(cur_dir, "firmware.bin"), "littlefs.bin": os.path.join(cur_dir, "littlefs.bin")}
        if legacy and legacy[0] == version:
            stored = {"firmware.bin": legacy[1], "littlefs.bin": legacy[2]}
        for name, new_path in (("firmware.bin", fw_bin), ("littlefs.bin", fs_bin)):
            if os.path.isfile(stored[name]) and not filecmp.cmp(stored[name], new_path, shallow=False):
                sys.exit("%s changed but version is still %s (release has no source fingerprint): bump MOTORBOY_VERSION" % (name, version))
        print("demo firmware %s matches the stored images; nothing to do" % version)
        return

    if legacy:
        history = adopt_legacy(*legacy)
        print("adopted legacy release %s" % legacy[0])
    os.makedirs(cur_dir, exist_ok=True)
    shutil.copy2(fw_bin, os.path.join(cur_dir, "firmware.bin"))
    shutil.copy2(fs_bin, os.path.join(cur_dir, "littlefs.bin"))

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    history = [h for h in history if h["version"] != version]
    history.insert(0, {"version": version, "published": now, "source": fp})

    keep = history[:KEEP_RELEASES]
    drop = history[KEEP_RELEASES:]
    for h in drop:
        d = os.path.join(RELEASES, h["version"])
        if os.path.isdir(d):
            shutil.rmtree(d)
            print("removed old release %s" % h["version"])
    history = keep
    if os.path.isdir(RELEASES):
        for name in os.listdir(RELEASES):
            if name not in {h["version"] for h in history}:
                shutil.rmtree(os.path.join(RELEASES, name))
                print("removed stray release folder %s" % name)

    os.makedirs(OUT, exist_ok=True)
    with open(HISTORY, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2)
        f.write("\n")

    releases = [entry_for(h["version"], base) for h in history]
    latest = releases[0]
    manifest = {"version": latest["version"]}
    for key in ("firmware", "filesystem"):
        if key in latest:
            manifest[key] = latest[key]
    manifest["releases"] = releases  # newest first; the app may install any of them
    with open(os.path.join(OUT, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    print("published demo firmware %s; keeping %d release(s): %s" %
          (version, len(history), ", ".join(h["version"] for h in history)))


if __name__ == "__main__":
    main()
''',
    'Android_App_Kotlin/gradle.properties': r'''org.gradle.jvmargs=-Xmx2048m -Dfile.encoding=UTF-8
android.useAndroidX=true
kotlin.code.style=official
android.nonTransitiveRClass=true

# Manifest JSON for internet OTA download (leave empty to disable). See README.
MB_OTA_URL=@@OTA_URL@@
''',
}


# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------
def log(msg):
    print("[motorboy] " + msg, flush=True)


def rand_string(n, alphabet):
    return "".join(secrets.choice(alphabet) for _ in range(n))


def load_or_create_build(pkg_dir, args):
    """Per-build values. Only the one-time setup code and the OTA URL: no Wi-Fi secret or token."""
    info_path = os.path.join(pkg_dir, "BUILD_INFO.json")
    saved = {}
    if os.path.isfile(info_path) and not args.new_secrets:
        try:
            with open(info_path, "r", encoding="utf-8") as f:
                saved = json.load(f)
            log("re-using setup code from existing BUILD_INFO.json")
        except (OSError, ValueError):
            saved = {}
    code = saved.get("SETUP_CODE") or ("%s-%s" % (rand_string(4, SETUP_ALPHABET), rand_string(4, SETUP_ALPHABET)))
    if not re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", code):
        raise SystemExit("saved SETUP_CODE is malformed; re-run with --new-secrets")
    ota = (args.ota_url if args.ota_url is not None else saved.get("OTA_URL", "")).strip()
    # the value is written into gradle.properties and Kotlin source: no quotes, spaces or backslashes
    if not re.fullmatch(r"|https://[^\s\"'\\]+", ota):
        raise SystemExit("--ota-url must be an https:// URL without spaces, quotes or backslashes")
    return {
        "SETUP_CODE": code,
        "OTA_URL": ota,
        "VERSION": VERSION,
    }


def render(text, ctx):
    for key, value in ctx.items():
        text = text.replace("@@%s@@" % key, value)
    left = re.findall(r"@@[A-Z_]+@@", text)
    if left:
        raise SystemExit("unresolved template tokens: %s" % sorted(set(left)))
    return text


def write_tree(pkg_dir, ctx):
    written = []
    for rel, content in sorted(FILES.items()):
        path = os.path.join(pkg_dir, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(render(content, ctx))
        written.append(rel)
    # one-time setup file for LittleFS (per box; deleted by the firmware after setup)
    setup_rel = "ESP8266_Firmware/data/setup.json"
    path = os.path.join(pkg_dir, *setup_rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"code": ctx["SETUP_CODE"]}, f)
    written.append(setup_rel)
    return written


def write_build_info(pkg_dir, ctx):
    with open(os.path.join(pkg_dir, "BUILD_INFO.json"), "w", encoding="utf-8") as f:
        json.dump(ctx, f, indent=2)
    txt = (
        "MotorBoy ECU Ecosystem V%(VERSION)s  (generated %(when)s)\n"
        "----------------------------------------------------------\n"
        "SETUP CODE  : %(SETUP_CODE)s   (print on the box; one-time, used by the app on first run)\n"
        "OTA manifest: %(OTA)s\n\n"
        "Wi-Fi name, password and app token are created by the ECU itself at setup.\n"
        "KEEP THIS FILE PRIVATE: anyone with the setup code can claim the box before its owner.\n"
    ) % dict(ctx, when=datetime.now().strftime("%Y-%m-%d %H:%M"), OTA=ctx["OTA_URL"] or "(disabled)")
    with open(os.path.join(pkg_dir, "BUILD_INFO.txt"), "w", encoding="utf-8") as f:
        f.write(txt)


def self_check(pkg_dir):
    """Static sanity checks on the generated tree."""
    problems = []
    for rel in list(FILES) + ["ESP8266_Firmware/data/setup.json"]:
        if not os.path.isfile(os.path.join(pkg_dir, *rel.split("/"))):
            problems.append("missing " + rel)
    if os.path.exists(os.path.join(pkg_dir, "ESP8266_Firmware", "include", "secrets.h")):
        problems.append("secrets.h must not be generated any more")
    node = shutil.which("node")
    if node:
        # the web UI is one self-contained page: check its inline <script>
        import re, tempfile
        page = os.path.join(pkg_dir, "ESP8266_Firmware", "data", "index.html")
        m = re.search(r"<script>([\s\S]*)</script>", open(page, encoding="utf-8").read())
        if not m:
            problems.append("no inline <script> in data/index.html")
        else:
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tf:
                tf.write(m.group(1))
            r = subprocess.run([node, "--check", tf.name], capture_output=True, text=True)
            os.unlink(tf.name)
            if r.returncode != 0:
                problems.append("JS syntax error in data/index.html: " + r.stderr.strip()[:300])
    else:
        log("node not found - skipping JS syntax check")
    web_total = 0
    data = os.path.join(pkg_dir, "ESP8266_Firmware", "data")
    for n in os.listdir(data):
        web_total += os.path.getsize(os.path.join(data, n))
    if web_total > 400 * 1024:
        problems.append("web UI too large for LittleFS budget (%d bytes)" % web_total)
    if problems:
        raise SystemExit("self-check failed:\n  " + "\n  ".join(problems))
    log("self-check OK (%d files, web UI %.1f KB)" % (len(FILES), web_total / 1024.0))


def make_zip(out_dir, pkg_dir):
    zpath = os.path.join(out_dir, PACKAGE + ".zip")
    if os.path.exists(zpath):
        os.remove(zpath)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for base, dirs, files in os.walk(pkg_dir):
            dirs[:] = sorted(d for d in dirs if d not in (".pio", ".gradle", "build", "release"))
            for name in sorted(files):
                full = os.path.join(base, name)
                arc = os.path.join(PACKAGE, os.path.relpath(full, pkg_dir)).replace(os.sep, "/")
                z.write(full, arc)
    log("zip  -> %s (%.1f KB)" % (zpath, os.path.getsize(zpath) / 1024.0))
    return zpath


def run(cmd, cwd):
    log("$ " + " ".join(cmd) + "   (in %s)" % os.path.relpath(cwd))
    return subprocess.run(cmd, cwd=cwd).returncode == 0


def pio_cmd():
    for c in ("pio", "platformio"):
        if shutil.which(c):
            return [c]
    return [sys.executable, "-m", "platformio"] if subprocess.run(
        [sys.executable, "-m", "platformio", "--version"], capture_output=True).returncode == 0 else None


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_all(pkg_dir):
    rel_dir = os.path.join(pkg_dir, "release")
    os.makedirs(rel_dir, exist_ok=True)
    ok = True
    pio = pio_cmd()
    fw_dir = os.path.join(pkg_dir, "ESP8266_Firmware")
    if pio:
        ok &= run(pio + ["run", "-e", PIO_ENV], fw_dir)
        ok &= run(pio + ["run", "-e", PIO_ENV, "-t", "buildfs"], fw_dir)
        b = os.path.join(fw_dir, ".pio", "build", PIO_ENV)
        for src, dst in (("firmware.bin", "firmware.bin"), ("littlefs.bin", "littlefs.bin")):
            if os.path.isfile(os.path.join(b, src)):
                shutil.copy2(os.path.join(b, src), os.path.join(rel_dir, dst))
                log("release/%s sha256=%s" % (dst, sha256_file(os.path.join(rel_dir, dst))))
    else:
        log("PlatformIO not found: install with `pip install platformio` to build the firmware")
        ok = False
    app_dir = os.path.join(pkg_dir, "Android_App_Kotlin")
    # the package does not carry gradle-wrapper.jar (binary), so the wrapper is only usable when it exists
    gw = os.path.join(app_dir, "gradlew.bat" if os.name == "nt" else "gradlew")
    jar = os.path.join(app_dir, "gradle", "wrapper", "gradle-wrapper.jar")
    gradle = gw if (os.path.isfile(gw) and os.path.isfile(jar)) else shutil.which("gradle")
    if gradle:
        if run([gradle, "assembleRelease", "--no-daemon"], app_dir):
            apk = os.path.join(app_dir, "app", "build", "outputs", "apk", "release", "app-release.apk")
            if os.path.isfile(apk):
                shutil.copy2(apk, os.path.join(rel_dir, "MotorBoyECU.apk"))
                log("release/MotorBoyECU.apk ready")
        else:
            ok = False
    else:
        log("Gradle not found: open Android_App_Kotlin in Android Studio or install Gradle 8.7+")
        ok = False
    return ok


def upload_all(pkg_dir, port):
    pio = pio_cmd()
    if not pio:
        raise SystemExit("PlatformIO not found: pip install platformio")
    fw_dir = os.path.join(pkg_dir, "ESP8266_Firmware")
    extra = ["--upload-port", port] if port else []
    if not run(pio + ["run", "-e", PIO_ENV, "-t", "upload"] + extra, fw_dir):
        raise SystemExit("firmware upload failed")
    if not run(pio + ["run", "-e", PIO_ENV, "-t", "uploadfs"] + extra, fw_dir):
        raise SystemExit("LittleFS upload failed")
    log("ESP8266 flashed (firmware + LittleFS)")


def main():
    ap = argparse.ArgumentParser(description="MotorBoy ECU Ecosystem V%s builder" % VERSION)
    ap.add_argument("--out", default="motorboy_out", help="output directory (default: motorboy_out)")
    ap.add_argument("--ota-url", default=None, help="manifest.json URL for internet OTA download (default: disabled)")
    ap.add_argument("--new-secrets", action="store_true", help="ignore saved BUILD_INFO.json and generate a new setup code")
    ap.add_argument("--no-zip", action="store_true", help="do not create the .zip")
    ap.add_argument("--build", action="store_true", help="build firmware, LittleFS image and APK")
    ap.add_argument("--upload", action="store_true", help="upload firmware + LittleFS to the ESP8266 via USB")
    ap.add_argument("--port", help="serial port for --upload (e.g. COM5 or /dev/ttyUSB0)")
    args = ap.parse_args()

    out_dir = os.path.abspath(args.out)
    pkg_dir = os.path.join(out_dir, PACKAGE)
    os.makedirs(pkg_dir, exist_ok=True)

    ctx = load_or_create_build(pkg_dir, args)
    # keep stale generated files out of the way (only files we own)
    for rel in FILES:
        p = os.path.join(pkg_dir, *rel.split("/"))
        if os.path.isfile(p):
            os.remove(p)
    write_tree(pkg_dir, ctx)
    write_build_info(pkg_dir, ctx)
    log("tree -> %s" % pkg_dir)
    self_check(pkg_dir)

    if not args.no_zip:
        make_zip(out_dir, pkg_dir)

    if args.build:
        if not build_all(pkg_dir):
            log("build finished with warnings/errors (see above)")
        elif not args.no_zip:
            make_zip(out_dir, pkg_dir)
    if args.upload:
        upload_all(pkg_dir, args.port)

    log("SETUP CODE for the box: %s   (also in BUILD_INFO.txt)" % ctx["SETUP_CODE"])
    log("done.")


if __name__ == "__main__":
    main()
