#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_motorboy_ecu.py  --  MotorBoy ECU Ecosystem V4.1 builder
==============================================================

Creates the project tree, packs it into MotorBoy_ECU_Ecosystem_V4.1.zip and (optionally)
builds / uploads it. No Wi-Fi secret or app token is compiled into the firmware or the APK.

First-time setup is done over USB (OTG) from the Android app: the app picks the Wi-Fi
role (the box broadcasts its own AP, joins the user's Wi-Fi, or both - see
PROVISIONING_OTG.md), and the box then generates its own SSID, password and app token.
There is no one-time setup code any more.

    python build_motorboy_ecu.py                       # generate folder + .zip
    python build_motorboy_ecu.py --build               # + pio run / buildfs / gradle assembleRelease
    python build_motorboy_ecu.py --build --upload      # + flash the ESP8266 (firmware + LittleFS)
    python build_motorboy_ecu.py --upload --port COM5  # explicit serial port

Only the Python standard library is required.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime

VERSION = "4.1.0"
PACKAGE = "MotorBoy_ECU_Ecosystem_V4.1"
PIO_ENV = "nodemcuv2"

# --------------------------------------------------------------------------------------
# Embedded project files.  @@NAME@@ tokens are replaced at generation time.
# --------------------------------------------------------------------------------------
FILES = {
    'README.md': r'''# MotorBoy ECU Ecosystem V@@VERSION@@

แพ็กเกจเดียว 2 ส่วน:

| โฟลเดอร์ | หน้าที่ |
|---|---|
| `ESP8266_Firmware/` | PlatformIO (C++ / LittleFS 4M2M) — K-Line ISO 9141-2, Flash engine, Hidden-SSID AP, OTA |
| `Android_App_Kotlin/` | แอป Native (minSdk 26) — เชื่อม Wi-Fi อัตโนมัติ, WebView เฉพาะแอป, Dual-OTA |
| `tools/make_ota_manifest.py` | สร้าง `manifest.json` สำหรับระบบอัปเดตผ่านอินเทอร์เน็ต |

**ไม่มีค่าลับใน firmware หรือ APK**
* การตั้งค่าครั้งแรกและการรีเซ็ต ทำผ่าน **USB (OTG) จากแอปเท่านั้น** — โปรโตคอลอยู่ที่ `PROVISIONING_OTG.md` (root ของ repo)
* ตอนตั้งค่า แอปเลือกบทบาท Wi-Fi ให้กล่อง: `auto` = ปล่อย Wi-Fi ตัวเอง (ตัวส่ง) **+** เข้า Wi-Fi ของผู้ใช้ (ตัวรับ, สั่ง `scan` ให้กล่องค้นหาเครือข่ายได้), `ap` = ปล่อย AP อย่างเดียว, `sta` = เข้า Wi-Fi เดิมอย่างเดียว
* ECU สุ่ม SSID / รหัส Wi-Fi / Token เอง เก็บใน EEPROM (แยกจาก LittleFS จึงไม่หายตอน OTA) แล้วรีสตาร์ท
* แก้ค่า Wi-Fi ทีหลังหรือรีเซ็ตกล่องที่ตั้งค่าแล้ว ต้องส่ง **token ปัจจุบัน** ผ่าน OTG (กล่องที่ถูกขโมยไปรีเซ็ตด้วยเครื่องอื่นไม่ได้)
* แอปเก็บค่าที่ได้รับไว้ใน preferences ส่วนตัวของแอป (`allowBackup=false`)

## 1) ฮาร์ดแวร์

```
ESP8266 GPIO15 (TX)  ──► L9637D ขา 4 (TX)
ESP8266 GPIO13 (RX)  ◄── L9637D ขา 1 (RX)
L9637D ขา 6 (K) ──► 510 Ω ไป VS  และ ──► ขา K-Line ของ ECU Honda (ขั้วต่อ DLC)
12V รถ ──► L9637D ขา 7 (VS)  |  บั๊กคอนเวอร์เตอร์ ──► 3.3V ให้ ESP8266 และ L9637D ขา 3 (VCC)  |  GND ร่วมกัน
⚠ ห้ามใช้ 5V กับ VCC: ขา RX/TX อ้างอิง VCC และ GPIO ของ ESP8266 รับได้เพียง 3.3V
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

* Wi-Fi: โหมดที่เลือกตอนตั้งค่า (auto = AP+STA / ap / sta), WPA2, ช่อง 6, สูงสุด 2 เครื่อง, AP ที่ IP `192.168.4.1`
* ความปลอดภัย: **ทุก Request** (รวมไฟล์สถิตและ `/update`) ต้องมี Header `X-MotorBoy-App: <token>`
  มิฉะนั้นตอบ `403 Forbidden` — ไม่รับ token ใน URL อีกแล้ว ไม่มี endpoint สำหรับตั้งค่าบน Wi-Fi แล้ว (ตั้งผ่าน OTG เท่านั้น)
* โหมด auto/sta: เมื่อกล่องต่อ Wi-Fi ของผู้ใช้ได้ จะประกาศ `motorboy-<id>.local` ผ่าน mDNS บนเครือข่ายนั้นด้วย
* ตั้งค่าครั้งแรก/รีเซ็ต: ผ่าน USB (OTG) — กล่องที่ยังไม่ตั้งค่าจะรอที่ USB ตลอด กล่องที่ตั้งแล้วเปิดหน้าต่างบริการ 5 วินาทีหลังบูต (ดู `PROVISIONING_OTG.md`)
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

- `-D MB_DEMO=1`: ค่าสดเป็นค่าจำลอง, ถือว่าเชื่อมกับ ECU แล้ว, ตั้งค่าครั้งแรกผ่าน OTG เช่นเดียวกับเครื่องจริง (ไม่มีรหัสพิเศษ)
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
* ตั้งค่าครั้งแรกผ่าน **USB/OTG** (`OtgProvisioner.kt` + `usb-serial-for-android`): เลือกโหมด Wi-Fi,
  ค้นหาเครือข่ายจากกล่อง แล้วบันทึก token/AP ที่กล่องสุ่มให้ (Token เก็บในเครื่อง ไม่ฝังใน APK)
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
# OTA manifest for the demo firmware (published by CI into firmware/demo/). Empty = OTA disabled.
MB_OTA_URL=https://raw.githubusercontent.com/sirisakboy/esp-tools-ecu/main/firmware/demo/manifest.json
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
        maven(url = "https://jitpack.io") // usb-serial-for-android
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
        versionCode = 42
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
    // USB-OTG provisioning: talks to the ESP8266 USB serial port (CP210x / CH340 / FTDI / PL2303).
    // v3.8.1: exact JitPack tag (v-prefixed) and built with compileSdk 34, matching this app
    // (3.12.0 requires compileSdk 35 -> checkDebugAarMetadata fails).
    implementation("com.github.mik3y:usb-serial-for-android:v3.8.1")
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
    <!-- First-time setup and factory reset go through the USB port (OTG cable from the phone). -->
    <uses-feature android:name="android.hardware.usb.host" android:required="false" />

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
    'Android_App_Kotlin/app/src/main/java/com/motorboy/ecu/CredentialStore.kt': r'''package com.motorboy.ecu

import android.content.Context

/**
 * Per-device secrets issued by the box during first-time setup over USB (OTG).
 *
 * Keys are written by [OtgProvisioner] once the box answers the provision command.
 * "ssid"/"pass" are the legacy keys of the pre-OTG app; they are still read so an
 * old install keeps working until re-provisioned.
 */
data class Credentials(
    val apSsid: String,
    val apPass: String,
    val token: String,
    val apHidden: Boolean = true,
    /** Wi-Fi role stored on the box: "auto" (AP+STA), "ap" or "sta". */
    val mode: String = "auto",
    val staSsid: String = "",
    /** IP to use for the STA-only role (empty = fall back to the box AP address). */
    val staIp: String = ""
) {
    val host: String get() = if (mode == "sta" && staIp.isNotBlank()) staIp else Ecu.AP_HOST
}

/**
 * Stores the device secrets in this app's private preferences (not in the APK, not in the repo).
 * android:allowBackup="false" in the manifest keeps the token out of cloud backups.
 */
object CredentialStore {
    private const val PREFS = "motorboy_device"

    fun load(ctx: Context): Credentials? {
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val ssid = p.getString("ap_ssid", null) ?: p.getString("ssid", null) ?: return null
        val pass = p.getString("ap_pass", null) ?: p.getString("pass", null) ?: return null
        val token = p.getString("token", null) ?: return null
        if (ssid.isEmpty() || pass.length < 8 || token.length < 32) return null
        return Credentials(
            apSsid = ssid,
            apPass = pass,
            token = token,
            apHidden = p.getBoolean("ap_hidden", true),
            mode = p.getString("mode", "auto") ?: "auto",
            staSsid = p.getString("sta_ssid", "") ?: "",
            staIp = p.getString("sta_ip", "") ?: ""
        )
    }

    fun save(ctx: Context, c: Credentials) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("ap_ssid", c.apSsid)
            .putString("ap_pass", c.apPass)
            .putString("token", c.token)
            .putBoolean("ap_hidden", c.apHidden)
            .putString("mode", c.mode)
            .putString("sta_ssid", c.staSsid)
            .putString("sta_ip", c.staIp)
            .commit()
    }

    fun clear(ctx: Context) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().clear().commit()
    }
}
''',
    'Android_App_Kotlin/app/src/main/java/com/motorboy/ecu/Ecu.kt': r'''package com.motorboy.ecu

import android.net.Network
import java.net.HttpURLConnection
import java.net.URL

/** Shared access point to the ESP8266 (always through the bound Wi-Fi network). */
object Ecu {
    const val HEADER = "X-MotorBoy-App"

    /** Default AP address; changed to a user network IP when the box runs in STA-only mode. */
    const val AP_HOST = "192.168.4.1"

    /**
     * Host the box is reachable on right now:
     *  - AP / AUTO mode: 192.168.4.1 (the box's own AP)
     *  - STA-only mode : the IP on the user's Wi-Fi (entered at OTG provisioning; the box also
     *    answers to "motorboy-<id>.local" via mDNS - resolve it with NsdManager if needed).
     */
    @Volatile
    var host: String = AP_HOST

    val base: String get() = "http://$host"

    /** Per-device app token, loaded from [CredentialStore] (never compiled into the APK). */
    @Volatile
    var token: String = ""

    /**
     * Wi-Fi network bound to this process (set by [WifiConnector]). All traffic to the box
     * goes through it; null = the box AP is not joined right now.
     */
    @Volatile
    var network: Network? = null

    /** Opens a connection to the ECU with the app secret header attached. */
    fun open(path: String, connectTimeout: Int = 6000, readTimeout: Int = 20000): HttpURLConnection {
        val url = URL(base + path)
        val conn = (network?.openConnection(url) ?: defaultNetworkOpen(url)) as HttpURLConnection
        conn.setRequestProperty(HEADER, token)
        conn.connectTimeout = connectTimeout
        conn.readTimeout = readTimeout
        return conn
    }

    /**
     * No bound ECU Wi-Fi: allowed ONLY in STA mode where the box lives on the phone's own
     * network (host differs from the AP address). Never send the secret header to the box AP
     * address through some other LAN - that would leak the token.
     */
    private fun defaultNetworkOpen(url: URL): java.net.URLConnection {
        if (host == AP_HOST) throw IllegalStateException("ยังไม่เชื่อมกับ Wi-Fi ของกล่อง")
        return url.openConnection()
    }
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
import android.net.Uri
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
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
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import org.json.JSONObject

class MainActivity : AppCompatActivity() {

    private lateinit var web: WebView
    private lateinit var overlay: LinearLayout
    private lateinit var status: TextView
    private lateinit var spinner: ProgressBar
    private lateinit var retry: Button
    private lateinit var otgBtn: Button

    private lateinit var wifi: WifiConnector
    private lateinit var ota: OtaManager
    private var otg: OtgProvisioner? = null

    // OTG setup panel (first-time setup and reset - USB only, there is no MB-SETUP AP)
    private lateinit var setupPanel: LinearLayout
    private lateinit var setupStatus: TextView
    private lateinit var staSsidInput: EditText
    private lateinit var staPassInput: EditText
    private lateinit var apSsidInput: EditText
    private lateinit var apPassInput: EditText
    private val modeButtons = mutableListOf<Button>()
    private var otgMode = "auto"
    private var otgApHidden = true
    private var otgBusy = false
    private var otgDeviceState: JSONObject? = null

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
        otgBtn = Button(this).apply {
            text = "ตั้งค่า / รีเซ็ตผ่าน OTG (USB)"; visibility = View.GONE
            setOnClickListener { showOtgSetup() }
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
            addView(otgBtn, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, 144).apply { topMargin = 16 })
        }
        root.addView(overlay, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))

        root.addView(buildSetupPanel(), FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        setContentView(root)

        ContextCompat.registerReceiver(this, batteryRx, IntentFilter(Intent.ACTION_BATTERY_CHANGED), ContextCompat.RECEIVER_NOT_EXPORTED)

        onBackPressedDispatcher.addCallback(this, object : androidx.activity.OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (setupPanel.visibility == View.VISIBLE && CredentialStore.load(this@MainActivity) != null) {
                    setupPanel.visibility = View.GONE
                    begin()
                } else if (web.canGoBack()) web.goBack() else finish()
            }
        })
        begin()
    }

    // ------------------------------------------------------------------ OTG setup panel
    private fun brandLabel(): TextView = TextView(this).apply {
        text = "MOTORBOY"; setTextColor(Color.WHITE); textSize = 13f; letterSpacing = 0.14f
        setBackgroundColor(Color.parseColor("#FF0033")); setPadding(24, 8, 24, 8)
        typeface = Typeface.DEFAULT_BOLD
    }

    private fun field(hint: String, secret: Boolean = false): EditText = EditText(this).apply {
        this.hint = hint
        setHintTextColor(Color.GRAY); setTextColor(Color.WHITE)
        gravity = Gravity.CENTER; textSize = 15f
        if (secret) {
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
    }

    private fun buildSetupPanel(): LinearLayout {
        setupStatus = TextView(this).apply {
            setTextColor(Color.parseColor("#ECEAF4")); textSize = 14f; gravity = Gravity.CENTER
        }
        staSsidInput = field("ชื่อ Wi-Fi ที่จะให้กล่องเชื่อม (ค้นหาได้)")
        staPassInput = field("รหัส Wi-Fi นั้น", secret = true)
        apSsidInput = field("ชื่อ Wi-Fi ของกล่อง (ว่าง = สุ่มให้)")
        apPassInput = field("รหัส Wi-Fi ของกล่อง (ว่าง = สุ่มให้)", secret = true)

        fun modeBtn(label: String, value: String): Button = Button(this).apply {
            text = label
            setOnClickListener { otgMode = value; styleModeButtons() }
            modeButtons.add(this)
        }
        val modeRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER
            addView(modeBtn("อัตโนมัติ", "auto"))
            addView(modeBtn("กล่องปล่อย Wi-Fi", "ap"))
            addView(modeBtn("เข้า Wi-Fi เดิม", "sta"))
        }
        val hiddenBtn = Button(this).apply {
            text = "ซ่อนชื่อ Wi-Fi กล่อง: เปิด"
            setOnClickListener { otgApHidden = !otgApHidden; text = if (otgApHidden) "ซ่อนชื่อ Wi-Fi กล่อง: เปิด" else "ซ่อนชื่อ Wi-Fi กล่อง: ปิด" }
        }
        val scanBtn = Button(this).apply {
            text = "ค้นหา Wi-Fi จากกล่อง"
            setOnClickListener { otgScan() }
        }
        val provisionBtn = Button(this).apply {
            text = "ตั้งค่ากล่อง (บันทึกและรีสตาร์ท)"
            setOnClickListener { otgProvision() }
        }
        val resetBtn = Button(this).apply {
            text = "รีเซ็ตกล่องใหม่จากโรงงาน"
            setOnClickListener { otgResetConfirm() }
        }

        setupPanel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.parseColor("#0A0A12"))
            setPadding(48, 48, 48, 48)
            visibility = View.GONE
            addView(brandLabel())
            addView(setupStatus, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 32 })
            addView(modeRow, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 32 })
            addView(hiddenBtn)
            addView(staSsidInput, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 24 })
            addView(scanBtn)
            addView(staPassInput, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 16 })
            addView(apSsidInput, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 16 })
            addView(apPassInput, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = 16 })
            addView(provisionBtn, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, 144).apply { topMargin = 32 })
            addView(resetBtn, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, 120).apply { topMargin = 16 })
        }
        styleModeButtons()
        return setupPanel
    }

    private fun styleModeButtons() {
        modeButtons.forEach { b ->
            val active = when (b.text.toString()) {
                "อัตโนมัติ" -> otgMode == "auto"
                "กล่องปล่อย Wi-Fi" -> otgMode == "ap"
                else -> otgMode == "sta"
            }
            b.setBackgroundColor(if (active) Color.parseColor("#00E5FF") else Color.parseColor("#222838"))
            b.setTextColor(if (active) Color.BLACK else Color.WHITE)
        }
        val wantSta = otgMode != "ap"
        val wantAp = otgMode != "sta"
        staSsidInput.isEnabled = wantSta
        staPassInput.isEnabled = wantSta
        apSsidInput.isEnabled = wantAp
        apPassInput.isEnabled = wantAp
    }

    private fun setupMsg(msg: String) {
        setupStatus.text = msg
    }

    private fun otgFail(msg: String) {
        otgBusy = false
        setupMsg("ตั้งค่าไม่สำเร็จ: $msg")
    }

    /** Shows the OTG wizard and starts the USB handshake. */
    private fun showOtgSetup() {
        overlay.visibility = View.GONE
        setupPanel.visibility = View.VISIBLE
        otgBusy = false
        setupMsg("เสียบกล่องเข้ากับมือถือด้วยสาย OTG แล้วเปิดกล่อง\nแอปจะเชื่อมผ่าน OTG ให้อัตโนมัติ (การตั้งค่าครั้งแรกและการรีเซ็ต ทำได้ทาง USB เท่านั้น)")
        val p = otg ?: OtgProvisioner(this).also { otg = it }
        if (otgDeviceState != null) { setupMsg(readyMessage(otgDeviceState!!)); return }
        p.requestPermission { granted ->
            runOnUiThread {
                if (!granted) { otgFail("ไม่ได้รับอนุญาตให้ใช้ USB"); return@runOnUiThread }
                otgConnect()
            }
        }
    }

    private fun readyMessage(j: JSONObject): String {
        val provisioned = j.optString("state") == "provisioned"
        val haveToken = CredentialStore.load(this) != null
        return when {
            !provisioned -> "กล่องพร้อมตั้งค่า (ยังไม่เคยตั้ง) — เลือกโหมด Wi-Fi แล้วกด “ตั้งค่ากล่อง”"
            haveToken -> "กล่องถูกตั้งค่าไว้แล้ว (มี token ในเครื่องนี้) — แก้ค่า Wi-Fi ได้เลย หรือรีเซ็ตใหม่"
            else -> "กล่องถูกตั้งค่าไว้กับ token อื่น — แก้ค่า/รีเซ็ตต้องใช้ token เดิม (ถ้าลืม ต้องกู้ค่าจากเครื่องที่ตั้งค่าไว้)"
        }
    }

    private fun otgConnect() {
        if (otgBusy) return
        otgBusy = true
        setupMsg("กำลังเชื่อม OTG... (ถ้าไม่ตอบ ให้ถอด-เสียบสาย USB ใหม่)")
        otg?.connect { j ->
            runOnUiThread {
                otgBusy = false
                if (j == null || !j.optBoolean("ok", false)) {
                    otgFail(j?.optString("error", "ติดต่อกล่องผ่าน USB ไม่ได้") ?: "ติดต่อกล่องผ่าน USB ไม่ได้")
                    return@runOnUiThread
                }
                otgDeviceState = j
                if (j.optString("state") == "provisioned") {
                    val c = CredentialStore.load(this)
                    if (c != null) Ecu.token = c.token
                }
                setupMsg(readyMessage(j))
            }
        }
    }

    private fun otgScan() {
        if (otgBusy) return
        otgBusy = true
        setupMsg("สั่งกล่องค้นหา Wi-Fi รอบตัว...")
        otg?.scan { nets ->
            runOnUiThread {
                otgBusy = false
                if (nets.isEmpty()) { otgFail("ไม่พบเครือข่าย (ลองกดเชื่อม OTG ใหม่ก่อนค้นหา)"); return@runOnUiThread }
                val names = nets.map { n -> "${n.ssid}  (${n.rssi} dBm${if (n.auth) "" else ", เปิด"})" }.toTypedArray()
                AlertDialog.Builder(this)
                    .setTitle("เลือก Wi-Fi ที่กล่องเห็น")
                    .setItems(names) { _, which -> staSsidInput.setText(nets[which].ssid) }
                    .setNegativeButton("ยกเลิก", null)
                    .show()
                setupMsg("เลือก Wi-Fi แล้วกรอกรหัส แล้วกด “ตั้งค่ากล่อง”")
            }
        }
    }

    private fun otgProvision() {
        if (otgBusy) return
        val apSsid = apSsidInput.text.toString().trim()
        val apPass = apPassInput.text.toString()
        val staSsid = staSsidInput.text.toString().trim()
        val staPass = staPassInput.text.toString()
        if (otgMode != "ap" && (staSsid.isEmpty() || staPass.length < 8)) {
            setupMsg("ต้องระบุชื่อ Wi-Fi และรหัส (อย่างน้อย 8 ตัว) ที่จะให้กล่องเชื่อม"); return
        }
        if (otgMode != "sta" && apPass.isNotEmpty() && apPass.length < 8) {
            setupMsg("รหัส Wi-Fi ของกล่องต้องยาวอย่างน้อย 8 ตัว (หรือเว้นว่างให้กล่องสุ่มให้)"); return
        }
        otgBusy = true
        setupMsg("กำลังบันทึกค่าลงกล่อง... (กล่องจะรีสตาร์ทเอง)")
        val c = CredentialStore.load(this)
        otg?.provision(otgMode, apSsid, apPass, staSsid, staPass, otgApHidden, c?.token) { j ->
            runOnUiThread {
                otgBusy = false
                if (j == null || !j.optBoolean("ok", false)) {
                    otgFail(j?.optString("error", "กล่องไม่ยอมรับค่า") ?: "กล่องไม่ยอมรับค่า")
                    return@runOnUiThread
                }
                val ap = j.optJSONObject("ap") ?: JSONObject()
                val saved = Credentials(
                    apSsid = ap.optString("ssid", apSsid),
                    apPass = ap.optString("pass", apPass).ifBlank { apPass },
                    token = j.optString("token", ""),
                    apHidden = ap.optBoolean("hidden", otgApHidden),
                    mode = j.optString("mode", otgMode),
                    staSsid = staSsid,
                    staIp = ""
                )
                CredentialStore.save(this, saved)
                otgDeviceState = null
                setupPanel.visibility = View.GONE
                otg?.close()
                begin()  // the box reboots with the new Wi-Fi; the normal connect flow takes over
            }
        }
    }

    private fun otgResetConfirm() {
        AlertDialog.Builder(this)
            .setTitle("รีเซ็ตกล่อง?")
            .setMessage("ลบชื่อ Wi-Fi, รหัส และ token ทั้งหมด แล้วตั้งค่าใหม่จากโรงงาน (กล่องจะรีสตาร์ท)\nกล่องที่ตั้งค่าแล้วต้องใช้ token ของเครื่องนี้ถึงจะรีเซ็ตได้")
            .setPositiveButton("รีเซ็ต") { _, _ -> otgReset() }
            .setNegativeButton("ยกเลิก", null)
            .show()
    }

    private fun otgReset() {
        if (otgBusy) return
        otgBusy = true
        setupMsg("กำลังรีเซ็ตกล่อง...")
        val c = CredentialStore.load(this)
        otg?.factoryReset(c?.token) { j ->
            runOnUiThread {
                otgBusy = false
                if (j == null || !j.optBoolean("ok", false)) {
                    otgFail(j?.optString("error", "รีเซ็ตไม่สำเร็จ") ?: "รีเซ็ตไม่สำเร็จ")
                    return@runOnUiThread
                }
                CredentialStore.clear(this)
                Ecu.token = ""
                otgDeviceState = null
                setupMsg("รีเซ็ตแล้ว — กล่องกลับเป็นของใหม่ ตั้งค่าใหม่ได้เลย")
            }
        }
    }

    // ------------------------------------------------------------------ flow
    private fun begin() {
        retry.visibility = View.GONE
        otgBtn.visibility = View.GONE
        spinner.visibility = View.VISIBLE
        overlay.visibility = View.VISIBLE
        status.text = getString(R.string.connecting)

        val need = mutableListOf<String>()
        if (Build.VERSION.SDK_INT >= 33) need += Manifest.permission.NEARBY_WIFI_DEVICES
        else need += Manifest.permission.ACCESS_FINE_LOCATION
        val missing = need.filter { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isEmpty()) startWifi() else permissions.launch(missing.toTypedArray())
    }

    /**
     * Auto-detect connect: in "auto"/"ap" the box always broadcasts its own AP, so the phone
     * joins it first. In "sta" (no AP) the box lives on the user's Wi-Fi and is found there
     * through mDNS ("motorboy-<id>.local"). If the AP join fails we also try mDNS before
     * giving up (the box may be reachable on the home network even in auto mode).
     */
    private fun startWifi() {
        val c = CredentialStore.load(this)
        if (c == null) {
            showOtgSetup()
            return
        }
        Ecu.token = c.token
        Ecu.host = c.host
        if (c.mode != "sta" && c.apSsid.isNotEmpty()) {
            wifi = WifiConnector(this, c.apSsid, c.apPass, hidden = c.apHidden)
            wifi.connect { state, detail ->
                when (state) {
                    WifiConnector.State.CONNECTING -> status.text = getString(R.string.connecting)
                    WifiConnector.State.CONNECTED -> onConnected()
                    WifiConnector.State.LOST -> if (!pageLoaded) { if (!discoverBox()) showFailure(getString(R.string.failed) + " ($detail)") }
                    WifiConnector.State.FAILED -> if (!discoverBox()) showFailure(getString(R.string.failed) + " ($detail)")
                }
            }
        } else {
            // STA-only: the phone must already be on the same Wi-Fi; find the box with mDNS.
            if (!discoverBox()) showFailure("ค้นหากล่องบนเครือข่ายไม่สำเร็จ (มือถือต้องอยู่ Wi-Fi เดียวกับกล่อง)")
        }
    }

    // ------------------------------------------------------------------ mDNS discovery (STA / fallback)
    private var nsd: NsdManager? = null
    private var nsdListener: NsdManager.DiscoveryListener? = null
    private var nsdBusy = false

    /**
     * Finds "motorboy-*.local" (HTTP) on the current network and opens the page on it.
     * Returns false when discovery cannot even start. A 20 s timeout reports failure.
     */
    private fun discoverBox(): Boolean {
        if (pageLoaded) return false
        if (nsdBusy) return true
        val manager = try {
            (getSystemService(Context.NSD_SERVICE) as NsdManager)
        } catch (e: Exception) {
            return false
        }
        nsdBusy = true
        nsd = manager
        status.text = getString(R.string.connecting) + " · ค้นหากล่องบนเครือข่าย..."
        val timeout = android.os.Handler(android.os.Looper.getMainLooper())
        val fail = Runnable {
            if (!nsdBusy || pageLoaded) return@Runnable
            nsdBusy = false
            stopDiscovery()
            showFailure("ไม่พบกล่องบนเครือข่ายนี้ (โหมดเข้า Wi-Fi เดิม: มือถือต้องอยู่ Wi-Fi เดียวกับกล่อง)")
        }
        timeout.postDelayed(fail, 20_000)
        val listener = object : NsdManager.DiscoveryListener {
            override fun onServiceFound(service: NsdServiceInfo) {
                if (!service.serviceName.startsWith("motorboy")) return
                manager.resolveService(service, object : NsdManager.ResolveListener {
                    override fun onServiceResolved(info: NsdServiceInfo) {
                        val ip = info.host?.hostAddress ?: return
                        timeout.removeCallbacks(fail)
                        nsdBusy = false
                        stopDiscovery()
                        Ecu.host = ip
                        onConnected()
                    }

                    override fun onResolveFailed(info: NsdServiceInfo, errorCode: Int) {
                        // keep scanning; the discovery timeout is the safety net
                    }
                })
            }

            override fun onServiceLost(service: NsdServiceInfo) {}
            override fun onDiscoveryStarted(serviceType: String) {}
            override fun onDiscoveryStopped(serviceType: String) {}
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {
                timeout.removeCallbacks(fail)
                nsdBusy = false
                showFailure("ค้นหากล่องบนเครือข่ายไม่สำเร็จ (รหัส $errorCode)")
            }

            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {}
        }
        try {
            manager.discoverServices("_http._tcp.", NsdManager.PROTOCOL_DNS_SD, listener)
            nsdListener = listener
            return true
        } catch (e: Exception) {
            timeout.removeCallbacks(fail)
            nsdBusy = false
            return false
        }
    }

    private fun stopDiscovery() {
        val manager = nsd ?: return
        val listener = nsdListener
        nsd = null
        nsdListener = null
        if (listener != null) runCatching { manager.stopServiceDiscovery(listener) }
    }

    private fun onConnected() {
        status.text = getString(R.string.connected)
        overlay.visibility = View.GONE
        if (!pageLoaded) {
            web.loadUrl(Ecu.base + "/", mapOf(Ecu.HEADER to Ecu.token))
        } else {
            web.reload()
        }
    }

    private fun showFailure(msg: String) {
        overlay.visibility = View.VISIBLE
        spinner.visibility = View.GONE
        retry.visibility = View.VISIBLE
        otgBtn.visibility = View.VISIBLE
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
        if (::wifi.isInitialized) wifi.disconnect()
        stopDiscovery()
        otg?.dispose()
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

    @JavascriptInterface
    fun otaPush() = ota.push()

    /** Download a file from the ECU (with the secret header) into Downloads/MotorBoy. */
    @JavascriptInterface
    fun download(path: String, name: String) {
        if (!path.startsWith("/api/download?f=")) return
        val safe = name.replace(Regex("[^A-Za-z0-9._-]"), "_")
        thread(name = "mb-download") {
            try {
                val c = Ecu.open(path, 6000, 60_000)
                if (c.responseCode != 200) throw IllegalStateException("HTTP ${c.responseCode}")
                val stamp = java.text.SimpleDateFormat("yyyyMMdd_HHmmss", java.util.Locale.US).format(java.util.Date())
                val fileName = safe.removeSuffix(".bin") + "_" + stamp + ".bin"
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
 *   "filesystem": { "url": "https://.../littlefs.bin",   "sha256": "<hex>" } }
 * Either section may be omitted.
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

    fun info(): JSONObject = JSONObject()
        .put("enabled", BuildConfig.MB_OTA_URL.isNotBlank())
        .put("version", prefs.getString("version", "") ?: "")
        .put("fwReady", fwFile.exists())
        .put("fsReady", fsFile.exists())
        .put("busy", busy.get())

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

    fun check() {
        if (BuildConfig.MB_OTA_URL.isBlank()) { ev("error", 0, "ยังไม่ได้ตั้งค่า URL อัปเดต"); return }
        if (!busy.compareAndSet(false, true)) return
        pool.execute {
            try {
                val net = internetNetwork() ?: throw IllegalStateException("ไม่มีอินเทอร์เน็ต (เปิด 4G/5G ก่อน)")
                ev("check", 2, "กำลังตรวจเวอร์ชัน")
                val mf = JSONObject(httpText(net, BuildConfig.MB_OTA_URL))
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
        if (sha.isBlank()) {
            // H5: a manifest without sha256 is rejected - never install an unverified binary
            throw IllegalStateException("Manifest ไม่ระบุ sha256 ปฏิเสธการอัปเดต")
        }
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
            if (!hex.equals(sha.trim(), ignoreCase = true)) {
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
    'Android_App_Kotlin/app/src/main/java/com/motorboy/ecu/OtgProvisioner.kt': r'''package com.motorboy.ecu

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import androidx.core.content.ContextCompat
import com.hoho.android.usbserial.driver.UsbSerialDriver
import com.hoho.android.usbserial.driver.UsbSerialPort
import com.hoho.android.usbserial.driver.UsbSerialProber
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * Talks to the ESP8266 over the USB port (OTG) using the MotorBoy provisioning protocol:
 * one JSON object per line, 115200 8N1. Protocol contract: PROVISIONING_OTG.md (repo root).
 *
 * First-time setup is mandatory over this link (no MB-SETUP AP any more):
 *   1. [connect]  - open the USB serial port, handshake {"cmd":"otg"}, read the box state
 *   2. [scan]     - the box lists the Wi-Fi networks it can see (for the STA role)
 *   3. [provision]- send the chosen Wi-Fi role/config; the box answers with the issued
 *                   token + AP credentials and reboots
 *   4. [factoryReset] - wipes the box (needs the current token once it is provisioned)
 */
class OtgProvisioner(private val ctx: Context) {

    data class ScanNet(val ssid: String, val rssi: Int, val auth: Boolean)

    private val main = Handler(Looper.getMainLooper())
    private val usb = ctx.getSystemService(Context.USB_SERVICE) as UsbManager
    private var port: UsbSerialPort? = null
    private var permissionCb: ((Boolean) -> Unit)? = null
    private val rx = StringBuilder()

    private val permissionRx = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) {
            val granted = i.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false)
            val cb = permissionCb
            permissionCb = null
            cb?.invoke(granted)
        }
    }

    // ------------------------------------------------------------------ device / permission

    fun findDriver(): UsbSerialDriver? =
        UsbSerialProber.getDefaultProber().findAllDrivers(usb).firstOrNull()

    fun device(): UsbDevice? = findDriver()?.device

    fun hasPermission(): Boolean {
        val d = device() ?: return false
        return usb.hasPermission(d)
    }

    private var receiverRegistered = false

    fun requestPermission(cb: (Boolean) -> Unit) {
        val d = device()
        if (d == null) {
            cb(false)
            return
        }
        if (usb.hasPermission(d)) {
            cb(true)
            return
        }
        permissionCb = cb
        if (!receiverRegistered) {
            ContextCompat.registerReceiver(ctx, permissionRx, IntentFilter(ACTION_USB_PERMISSION), ContextCompat.RECEIVER_NOT_EXPORTED)
            receiverRegistered = true
        }
        val flags = if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
        val intent = Intent(ACTION_USB_PERMISSION).setPackage(ctx.packageName)
        val pi = PendingIntent.getBroadcast(ctx, 0, intent, flags)
        usb.requestPermission(d, pi)
    }

    /** Unregisters the USB-permission receiver and closes the port. Call from Activity.onDestroy(). */
    fun dispose() {
        if (receiverRegistered) {
            runCatching { ctx.unregisterReceiver(permissionRx) }
            receiverRegistered = false
        }
        closePort()
    }

    // ------------------------------------------------------------------ line transport

    private fun openPort() {
        closePort()
        val driver = findDriver() ?: throw IllegalStateException("ไม่พบอุปกรณ์ USB serial (เสียบสาย OTG อีกครั้ง)")
        val p = driver.ports[0]
        p.open(usb.openDevice(driver.device))
        p.setParameters(BAUD, 8, UsbSerialPort.STOPBITS_1, UsbSerialPort.PARITY_NONE)
        port = p
    }

    private fun closePort() {
        val p = port
        port = null
        rx.setLength(0)
        if (p != null) runCatching { p.close() }
    }

    private fun send(line: String) {
        val p = port ?: throw IllegalStateException("USB ยังไม่เปิด")
        p.write((line + "\n").toByteArray(Charsets.UTF_8), WRITE_TIMEOUT_MS)
    }

    /** Reads one JSON line; keeps partial data between calls. Null = timed out. */
    private fun readLine(timeoutMs: Long): String? {
        val p = port ?: throw IllegalStateException("USB ยังไม่เปิด")
        val deadline = System.currentTimeMillis() + timeoutMs
        val buf = ByteArray(256)
        while (System.currentTimeMillis() < deadline) {
            val nl = rx.indexOf("\n")
            if (nl >= 0) {
                val line = rx.substring(0, nl).trim()
                rx.delete(0, nl + 1)
                if (line.isNotEmpty()) return line
                continue
            }
            if (rx.length > 4096) rx.setLength(0)
            val wait = minOf(deadline - System.currentTimeMillis(), 200L)
            val n = try {
                p.read(buf, wait.coerceAtLeast(50L).toInt())
            } catch (e: Exception) {
                if (System.currentTimeMillis() >= deadline) 0 else throw e
            }
            if (n > 0) rx.append(String(buf, 0, n, Charsets.UTF_8))
        }
        val nl = rx.indexOf("\n")
        if (nl >= 0) {
            val line = rx.substring(0, nl).trim()
            rx.delete(0, nl + 1)
            if (line.isNotEmpty()) return line
        }
        return null
    }

    private fun readJson(timeoutMs: Long): JSONObject? {
        val deadline = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < deadline) {
            val line = readLine(deadline - System.currentTimeMillis()) ?: return null
            val j = runCatching { JSONObject(line) }.getOrNull() ?: continue
            if (j.has("ok")) return j  // skip the periodic {"evt":"otg-ready"} greetings
        }
        return null
    }

    private fun onUi(cb: (JSONObject?) -> Unit, value: JSONObject?) {
        main.post { cb(value) }
    }

    private fun exec(cb: (JSONObject?) -> Unit, block: () -> JSONObject) {
        thread(name = "mb-otg") {
            val result = try {
                block()
            } catch (e: Exception) {
                JSONObject().put("ok", false).put("error", e.message ?: "ผิดพลาด")
            }
            onUi(cb, result)
        }
    }

    // ------------------------------------------------------------------ protocol steps

    /**
     * Opens the port and handshakes. Most NodeMCU-style boards auto-reset when the port
     * opens, so a few retries cover the reboot + the 5 s service window. Null on failure.
     */
    fun connect(cb: (JSONObject?) -> Unit) {
        thread(name = "mb-otg") {
            var lastError = "ไม่ตอบสนอง"
            repeat(10) {
                try {
                    openPort()
                    rx.setLength(0)
                    send(PROTO_HELLO)
                    val j = readJson(HANDSHAKE_TIMEOUT_MS)
                    if (j != null && j.optBoolean("ok", false)) {
                        onUi(cb, j)
                        return@thread
                    }
                    if (j != null) lastError = j.optString("error", lastError)
                } catch (e: Exception) {
                    lastError = e.message ?: lastError
                }
                closePort()
                runCatching { Thread.sleep(700) }
            }
            onUi(cb, JSONObject().put("ok", false).put("error", lastError))
        }
    }

    /** {"cmd":"scan"} -> list of networks the box can see. */
    fun scan(cb: (List<ScanNet>) -> Unit) {
        exec({ j -> cb(toNets(j)) }, {
            send(PROTO_SCAN)
            val j = readJson(SCAN_TIMEOUT_MS) ?: throw IllegalStateException("กล่องไม่ตอบ (scan)")
            j
        })
    }

    /** {"cmd":"provision"} with the chosen Wi-Fi role. Response carries token + AP config. */
    fun provision(
        mode: String,
        apSsid: String,
        apPass: String,
        staSsid: String,
        staPass: String,
        hidden: Boolean,
        token: String?,
        cb: (JSONObject?) -> Unit
    ) {
        exec({ j -> j }, {
            val wf = JSONObject().put("mode", mode).put("hidden", hidden)
            if (apSsid.isNotBlank()) wf.put("ap_ssid", apSsid.trim())
            if (apPass.isNotBlank()) wf.put("ap_pass", apPass)
            if (staSsid.isNotBlank()) wf.put("sta_ssid", staSsid.trim())
            if (staPass.isNotBlank()) wf.put("sta_pass", staPass)
            val cmd = JSONObject().put("cmd", "provision").put("wifi", wf)
            if (!token.isNullOrBlank()) cmd.put("token", token)
            send(cmd.toString())
            val j = readJson(PROVISION_TIMEOUT_MS) ?: throw IllegalStateException("กล่องไม่ตอบ (provision)")
            if (!j.optBoolean("ok", false)) throw IllegalStateException(j.optString("error", "ปฏิเสธคำสั่ง"))
            j
        })
    }

    /** {"cmd":"factory_reset"} - needs the current token once the box is provisioned. */
    fun factoryReset(token: String?, cb: (JSONObject?) -> Unit) {
        exec({ j -> j }, {
            val cmd = JSONObject().put("cmd", "factory_reset")
            if (!token.isNullOrBlank()) cmd.put("token", token)
            send(cmd.toString())
            val j = readJson(RESET_TIMEOUT_MS) ?: throw IllegalStateException("กล่องไม่ตอบ (reset)")
            if (!j.optBoolean("ok", false)) throw IllegalStateException(j.optString("error", "ปฏิเสธคำสั่ง"))
            j
        })
    }

    fun close() {
        thread(name = "mb-otg-close") { closePort() }
    }

    // ------------------------------------------------------------------ helpers

    private fun toNets(j: JSONObject?): List<ScanNet> {
        if (j == null || !j.optBoolean("ok", false)) return emptyList()
        val arr = j.optJSONArray("networks") ?: return emptyList()
        val out = mutableListOf<ScanNet>()
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            out.add(ScanNet(o.optString("ssid"), o.optInt("rssi"), o.optBoolean("auth", true)))
        }
        return out.sortedByDescending { it.rssi }
    }

    companion object {
        const val ACTION_USB_PERMISSION = "com.motorboy.ecu.USB_PERMISSION"
        const val BAUD = 115200
        private const val WRITE_TIMEOUT_MS = 2000
        private const val HANDSHAKE_TIMEOUT_MS = 4000L
        private const val SCAN_TIMEOUT_MS = 9000L
        private const val PROVISION_TIMEOUT_MS = 10000L
        private const val RESET_TIMEOUT_MS = 10000L
        private const val PROTO_HELLO = "{\"cmd\":\"otg\"}"
        private const val PROTO_SCAN = "{\"cmd\":\"scan\"}"
    }
}
''',
    'Android_App_Kotlin/app/src/main/java/com/motorboy/ecu/SecureWebViewClient.kt': r'''package com.motorboy.ecu

import android.graphics.Bitmap
import android.net.Uri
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

    private fun currentHost(): String = Uri.parse(Ecu.base).host ?: Ecu.host

    override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
        val uri = request.url
        if (uri.host != currentHost()) return reply(403, "Blocked", "blocked")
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
        request.url.host != currentHost()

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
 * Dual-version automatic Wi-Fi join for the box's own AP (credentials from [CredentialStore],
 * issued during OTG provisioning).
 *  - Android 8-9  (API 26-28): WifiConfiguration + BroadcastReceiver
 *  - Android 10+  (API 29+)  : WifiNetworkSpecifier + bindProcessToNetwork
 * An empty [pass] would mean an open network (supported for completeness; the box's AP is WPA2).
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
        wifi.configuredNetworks?.filter { it.SSID == quoted }?.forEach { wifi.removeNetwork(it.networkId) }
        val id = wifi.addNetwork(conf)
        if (id < 0) {
            post(State.FAILED, "addNetwork")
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
    <base-config cleartextTrafficPermitted="false" />
    <!-- The ESP8266 access point serves plain HTTP on its private subnet only. -->
    <domain-config cleartextTrafficPermitted="true">
        <domain includeSubdomains="false">192.168.4.1</domain>
    </domain-config>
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

; Demo firmware for bench / app / OTA tests (no K-Line). First-time setup via OTG like a real box.
; Bump MOTORBOY_VERSION whenever this env changes: the app skips a manifest with an unchanged version.
[env:nodemcuv2_demo]
board = nodemcuv2
build_flags =
    -D MB_DEMO=1
    -D MOTORBOY_VERSION=\"demo-0.2.0\"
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

    <div class="card hide" id="ota-card">
      <div class="lbl">OTA · อัปเดตผ่านแอป</div>
      <div class="desc" id="ota-note">ยังไม่ได้ตรวจ</div>
      <div class="desc mono" id="ota-prog"></div>
      <button class="btn btn-out" id="btn-ota-check" type="button">ตรวจไฟล์อัปเดต</button>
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
      <button class="btn btn-cy" id="btn-write" type="button" disabled>WRITE ECU FLASH</button>
      <button class="btn btn-out" id="btn-read-ecu" type="button">READ / BACKUP ECU (.BIN)</button>
      <button class="btn btn-out" id="btn-save-upload" type="button" disabled>SAVE UPLOADED FILE (.BIN)</button>
      <button class="btn btn-out-red" id="btn-recovery" type="button" disabled>RECOVERY (SAFE-SPEED)</button>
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
    downloadPath: (which) => '/api/download?f=' + which,
    // firmware key -> UI key. Edit if livemap.json renames channels.
    keyMap: { rpm: 'rpm', tps: 'tps', bat: 'bat', ect: 'ect', o2: 'o2', ign: 'ign', inj: 'inj' },
  };
})();

/* =====================================================================
 * DEMO — offline simulator with the same method shapes as ECU_ADAPTER.
 * Used on file:// or after repeated link failures. Values are fake.
 * ===================================================================== */
const DEMO = (() => {
  const t0 = Date.now();
  let connected = false, liveOn = false, file = null, checked = null;
  let job = { kind: 'none', state: 'idle', stage: '', pct: 0, done: 0, total: 0, msg: '' };
  let timer = null;
  let dtcCodes = [{ code: 12, active: true }, { code: 37, active: false }];
  const KB_OK = [32, 48, 64, 96, 128, 192, 256, 384];
  const wait = (ms, v) => new Promise(r => setTimeout(() => r(v), ms));
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

  function runJob(kind, msg) {
    job = { kind, state: 'running', stage: 'simulate', pct: 0, done: 0, total: 100, msg };
    clearInterval(timer);
    timer = setInterval(() => {
      job.pct = clamp(job.pct + 4, 0, 100); job.done = job.pct;
      if (job.pct >= 100) { clearInterval(timer); job.state = 'done'; job.msg = 'SIMULATION: เสร็จ (ไม่มีการเขียน ECU จริง)'; }
    }, 300);
  }

  return {
    name: 'demo',
    init: () => '',
    hasToken: () => true,
    status: () => wait(80, {
      link: { ecu: connected, id: connected ? '8E1A002C' : '', live: liveOn, ok: 1, err: 0, rtt: 42 },
      job: { ...job }, files: { upload: file ? file.size : 0 },
    }),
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
  const v = batteryV();
  const safe = batterySafe();
  $('safe-card').classList.toggle('lock', !safe);
  $('safe-txt').className = 'big ' + (safe ? 'g' : 'r');
  $('safe-txt').textContent = v == null ? 'NO LIVE DATA' : (safe ? 'SAFE' : 'LOW BATT LOCK');
  $('safe-v').innerHTML = (v == null ? '--' : v.toFixed(1)) + '<small>V</small>';
  const fi = S.fileInfo;
  const ready = !!(fi && fi.sizeOk && fi.valid && S.connected && safe && !jobRunning());
  $('btn-write').disabled = !ready;
  $('btn-read-ecu').disabled = !(S.connected && !jobRunning());
  $('btn-read').disabled = !S.connected;
  $('btn-recovery').disabled = !(S.connected && !jobRunning());
  $('btn-save-upload').disabled = !(S.connected && S.fileLoaded);
  $('btn-clear').disabled = !(S.connected && S.dtcRead);
  const fi2 = S.fileInfo;
  $('btn-ck').disabled = !S.fileLoaded || jobRunning();
  $('btn-ck').textContent = 'CHECK (' + (ckAlgo === 'auto' ? 'AUTO' : 'SUM' + ckAlgo) + ')';
  $('btn-fix').disabled = !(S.fileLoaded && fi2 && fi2.sizeOk && !fi2.valid) || jobRunning();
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
  $('btn-abort').classList.toggle('hide', job.state !== 'running');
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

/* ---------- OTA (Android app only; the APK provides window.MotorBoyNative) ----------
 * The APK calls window.MOTORBOY.PROJECT.GARAGE.nativeEvent('ota', json) for progress. */
let otaTimer = null;
function otaInfo() {
  try { return JSON.parse(window.MotorBoyNative.otaInfo()); } catch (e) { return null; }
}
function otaRender(i) {
  if (!i) return;
  const parts = [];
  if (!i.enabled) parts.push('ยังไม่ได้ตั้งค่า URL อัปเดต (MB_OTA_URL)');
  else if (i.version) parts.push('เวอร์ชันที่โหลดไว้: ' + i.version);
  if (i.fwReady) parts.push('Firmware พร้อม');
  if (i.fsReady) parts.push('UI พร้อม');
  $('ota-note').textContent = parts.join(' · ') || 'ยังไม่มีไฟล์อัปเดต';
  $('btn-ota-check').disabled = !i.enabled || S.otaRunning;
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
async function act(label, fn) {
  try {
    const r = await fn();
    if (r && r.ok === false) throw new Error(r.error || 'failed');
    return r;
  } catch (e) {
    log(label + ' ล้มเหลว: ' + e.message, 'e');
    throw e;
  }
}

async function connectEcu() {
  try {
    await act('CONNECT', () => S.backend.connect());
    await act('LIVE', () => S.backend.liveMode(true));
    log('เชื่อมต่อ ECU แล้ว', 's');
  } catch (e) {}
}

async function downloadFile(which) {
  const path = S.backend.downloadPath(which);
  const name = 'motorboy_' + which + '.bin';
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
  if (window.MotorBoyNative) { initNativeOta(); }
  else if (!tok && !hasNative) log('ไม่พบ token: หน้านี้ใช้ได้เฉพาะในแอป MotorBoy', 'w');

  document.querySelectorAll('.tab').forEach(t => t.addEventListener('click', () => setView(t.dataset.v)));
  $('pill').addEventListener('click', () => { if (!S.connected) connectEcu(); });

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
  $('btn-recovery').addEventListener('click', async () => {
    if (!confirm('เริ่มกู้ชีพกล่อง (Safe-Speed)? ห้ามปิดสวิตช์กุญแจระหว่างทำงาน')) return;
    try {
      await act('RECOVERY', () => S.backend.startFlash(true));
      log('เริ่มกู้ชีพกล่อง (Safe-Speed)', 'w');
      pollStatus();
    } catch (e) {}
  });
  $('btn-scan').addEventListener('click', startHealthScan);
  $('btn-abort').addEventListener('click', async () => {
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

// Building ecu_src directly (CI) leaves the builder's @@VERSION@@ placeholder unresolved;
// report a clean version string instead of the literal placeholder.
inline const char* versionString() {
  return (MOTORBOY_VERSION[0] == '@') ? "0.0.0-dev" : MOTORBOY_VERSION;
}

// ---------- Wi-Fi ----------
constexpr uint8_t  WIFI_CHANNEL   = 6;   // channel of the box's own AP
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

// ---------- First-time setup / service over USB (OTG from the app) ----------
// UART0 stays on the USB pins after boot until the K-Line transport takes it over
// (Serial.swap() in kline.h). The Android app talks a one-line-per-JSON protocol,
// see PROVISIONING_OTG.md at the repo root.
constexpr uint32_t OTG_BAUD       = 115200;  // USB serial speed while UART0 is on the USB pins
constexpr uint16_t OTG_WINDOW_MS  = 5000;    // provisioned device: service window after boot
constexpr uint8_t  OTG_PROTO      = 1;       // protocol version (app must match)
constexpr bool     AP_HIDDEN_DEFAULT = true; // own AP hidden unless provisioning says otherwise
constexpr uint8_t  SCAN_MAX          = 15;   // networks returned by {"cmd":"scan"}
constexpr uint16_t SCAN_TIMEOUT_MS   = 6000;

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
  uint8_t pct() const { return total ? (uint8_t)(((uint64_t)done * 100ULL) / total) : 0; }
  void abort() { if (busy()) abortReq_ = true; }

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
    reset(JobKind::Dump, false);
    outPath_ = cfg::F_DUMP;
    setStage("info");
    setMsg("ตรวจขนาดแฟลช ECU");
    phase = Phase::Info;
    state = JobState::Running;
    return true;
  }

  bool startFlash(bool recovery, String& err) {
    if (busy()) { err = "งานอื่นกำลังทำงาน"; return false; }
    const char* path = recovery ? cfg::F_BACKUP : cfg::F_UPLOAD;
    ck::Report r;
    if (!ck::analyze(path, r) || !r.exists) { err = recovery ? "ไม่พบ /backup_orig.bin" : "ยังไม่ได้เลือกไฟล์"; return false; }
    if (!r.sizeOk) { err = "ขนาดไฟล์ไม่รองรับ (32–384KB)"; return false; }
    if (!r.valid) { err = "Checksum ไม่ผ่าน กรุณาตรวจเช็ก/ซ่อมก่อน"; return false; }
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
      if (!LittleFS.exists(cfg::F_BACKUP)) {
        if (!copyFile(cfg::F_DUMP, cfg::F_BACKUP)) return fail("สำรอง /backup_orig.bin ไม่สำเร็จ (พื้นที่เต็ม?)");
      }
      if (!backupOk()) return fail("ไฟล์สำรองไม่ครบถ้วน อย่าใช้ Recovery จากไฟล์นี้ — ดูดใหม่ก่อนแฟลช");
      setMsg("ดูดไฟล์สำเร็จ");
      state = JobState::Done;
      phase = Phase::End;
      return;
    }
    // The backup was just read straight from the ECU: verify it is complete BEFORE
    // the erase phase - an incomplete backup plus a failed write would be unrecoverable.
    if (kind == JobKind::Flash && !backupOk())
      return fail("สำรองไฟล์เดิมไม่ครบ ยกเลิกก่อนลบ (ยังไม่ได้ลบ)");
    beginEnter();
  }

  // Backup completeness gate: /backup_orig.bin must exist and match the flash size.
  bool backupOk() {
    File f = LittleFS.open(cfg::F_BACKUP, "r");
    if (!f) return false;
    bool ok = f.size() == total && total > 0;
    f.close();
    return ok;
  }

  bool copyFile(const char* from, const char* to) {
    File a = LittleFS.open(from, "r");
    if (!a) return false;
    File b = LittleFS.open(to, "w");
    if (!b) { a.close(); return false; }
    uint8_t buf[256];
    bool ok = true;
    while (a.available()) {
      size_t n = a.read(buf, sizeof(buf));
      if (!n) { ok = false; break; }
      if (b.write(buf, n) != n) { ok = false; break; }
      yield();
    }
    a.close();
    b.close();
    return ok;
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
    if (!tx(cfg::CMD_FLASH_SESSION, d, 1, out, n) || n < 2 || out[1] != cfg::SUB_ENTER) return fail("ECU ไม่ยอมเข้าโหมดแฟลช");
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
    'ESP8266_Firmware/include/provision.h': r'''// Per-device secrets: app token + Wi-Fi configuration (v2, provisioned over USB/OTG).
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
''',
    'ESP8266_Firmware/src/main.cpp': r'''// MotorBoy ECU Ecosystem - ESP8266 firmware
// Hidden-SSID AP + app-exclusive HTTP API + Honda K-Line + Flash engine + dual OTA.
#include <Arduino.h>
#include <math.h>
#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>
#include <ESP8266mDNS.h>
#include <LittleFS.h>
#include <Updater.h>
#include <ArduinoJson.h>

#include "config.h"
#include "kline.h"
#include "checksum.h"
#include "livemap.h"
#include "ecu_flash.h"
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
static bool mdnsUp = false;  // mDNS "motorboy-<id>.local" advertised once the STA link is up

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
  d["ver"] = cfg::versionString();
  d["demo"] = demoBuild();
  d["uptime"] = millis() / 1000;
  d["heap"] = ESP.getFreeHeap();
  d["now"] = millis();
  JsonObject w = d.createNestedObject("wifi");
  w["mode"] = prov::modeName(prov::cur.wifiMode);
  JsonObject wAp = w.createNestedObject("ap");
  wAp["ssid"] = prov::cur.apSsid;
  wAp["hidden"] = prov::cur.apHidden;
  wAp["ip"] = WiFi.softAPIP().toString();
  JsonObject wSta = w.createNestedObject("sta");
  wSta["ssid"] = prov::cur.staSsid;
  wSta["connected"] = WiFi.status() == WL_CONNECTED;
  wSta["ip"] = WiFi.localIP().toString();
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
  JsonObject j = d.createNestedObject("job");
  j["kind"] = job.kindName();
  j["state"] = job.stateName();
  j["stage"] = job.stage;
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
  if (job.busy()) return sendErr(409, "กำลังทำงานแฟลชอยู่");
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
  liveOn = server.arg("on") == "1" && ecuConnected;
  sendOk();
}

static void apiDtc() {
#ifdef MB_DEMO
  return sendErr(501, DEMO_MSG);
#endif
  if (job.busy()) return sendErr(409, "กำลังทำงานแฟลชอยู่");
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
  if (job.busy()) return sendErr(409, "กำลังทำงานแฟลชอยู่");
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
  if (job.busy()) return sendErr(409, "กำลังทำงานแฟลชอยู่");
  String mode = server.arg("mode");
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
  String err;
  bool rec = server.arg("recovery") == "1";
  if (!batteryAllowsFlash(err)) return sendErr(412, err);
  liveOn = false;
  if (!job.startFlash(rec, err)) return sendErr(409, err);
  sendOk();
}

static void apiAbort() {
  job.abort();
  sendOk();
}

static void apiDownload() {
  if (job.busy()) return sendErr(409, "กำลังทำงานแฟลชอยู่");  // file is being written mid-job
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
    if (job.busy()) { uploadErr = "กำลังทำงานแฟลชอยู่"; return; }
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
    if (job.busy()) { otaErr = "กำลังทำงานแฟลชอยู่"; return; }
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

// ------------------------------------------------------------------ OTG provisioning / service
// UART0 stays on the USB pins until the K-Line transport takes it over (Serial.swap()).
// A factory device (nothing in EEPROM) waits here forever: first-time setup is ONLY possible
// through the USB port from the app (OTG). A provisioned device opens a short service window
// at every boot so the app can reconfigure Wi-Fi or factory-reset with the current token.
// Protocol: one JSON per line, see PROVISIONING_OTG.md at the repo root.
static String otgBuf;

static void otgSendDoc(JsonDocument& d) {
  String s;
  serializeJson(d, s);
  Serial.print(s);
  Serial.print('\n');
  Serial.flush();
}

static void otgErr(const char* msg) {
  StaticJsonDocument<160> d;
  d["ok"] = false;
  d["error"] = msg;
  otgSendDoc(d);
}

static void otgEvt(const char* evt) {
  StaticJsonDocument<192> d;
  d["evt"] = evt;
  d["proto"] = cfg::OTG_PROTO;
  d["ver"] = cfg::versionString();
  d["state"] = prov::ready ? "provisioned" : "unprovisioned";
  otgSendDoc(d);
}

// true when a complete line is available in `line`
static bool otgPollLine(String& line) {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      line = otgBuf;
      otgBuf = "";
      line.trim();
      if (line.length()) return true;
      continue;
    }
    if (otgBuf.length() < 600) otgBuf += c;
  }
  return false;
}

static void otgFillStatus(StaticJsonDocument<768>& d) {
  d["ok"] = true;
  d["proto"] = cfg::OTG_PROTO;
  d["ver"] = cfg::versionString();
  d["state"] = prov::ready ? "provisioned" : "unprovisioned";
  d["mode"] = prov::modeName(prov::cur.wifiMode);
  JsonObject ap = d.createNestedObject("ap");
  ap["ssid"] = prov::cur.apSsid;
  ap["hidden"] = prov::cur.apHidden;
  ap["ip"] = "192.168.4.1";
  JsonObject st = d.createNestedObject("sta");
  st["ssid"] = prov::cur.staSsid;
}

static void otgHandleLine(const String& line) {
  StaticJsonDocument<768> in;
  if (deserializeJson(in, line) != DeserializationError::Ok) return otgErr("JSON ไม่ถูกต้อง");
  const char* cmd = in["cmd"] | "";

  if (!strcmp(cmd, "otg") || !strcmp(cmd, "ping") || !strcmp(cmd, "status")) {
    StaticJsonDocument<768> d;
    otgFillStatus(d);
    if (strcmp(cmd, "status") != 0) d["evt"] = "otg";
    otgSendDoc(d);
    return;
  }

  if (!strcmp(cmd, "scan")) {
    // the box searches for the user's Wi-Fi: the app shows the list to pick from
    WiFi.mode(WIFI_STA);
    WiFi.scanNetworks(true, true);
    uint32_t t0 = millis();
    int32_t n = WiFi.scanComplete();
    while (n == WIFI_SCAN_RUNNING && millis() - t0 < cfg::SCAN_TIMEOUT_MS) {
      delay(10);
      n = WiFi.scanComplete();
    }
    WiFi.scanDelete();
    if (n < 0) return otgErr("สแกน Wi-Fi ไม่สำเร็จ");
    DynamicJsonDocument d(2048);
    d["ok"] = true;
    JsonArray arr = d.createNestedArray("networks");
    for (int32_t i = 0; i < n && i < (int32_t)cfg::SCAN_MAX; i++) {
      JsonObject net = arr.createNestedObject();
      net["ssid"] = WiFi.SSID((uint8_t)i);
      net["rssi"] = WiFi.RSSI((uint8_t)i);
      net["ch"] = WiFi.channel((uint8_t)i);
      net["auth"] = WiFi.encryptionType((uint8_t)i) != ENC_TYPE_NONE;
    }
    otgSendDoc(d);
    return;
  }

  if (!strcmp(cmd, "provision")) {
    if (prov::ready) {
      // the box already belongs to someone: changing Wi-Fi needs the current app token
      String tok = in["token"] | "";
      if (!tokenEquals(tok)) return otgErr("token ไม่ถูกต้อง (ต้องใช้ token ปัจจุบันเพื่อแก้การตั้งค่า)");
    }
    JsonObject wf = in["wifi"];
    prov::Secrets s;
    if (prov::ready) s = prov::cur;  // keep everything the request does not override
    uint8_t modeEnum = prov::ready ? (uint8_t)prov::cur.wifiMode : (uint8_t)prov::MODE_AUTO;
    if (wf["mode"].is<const char*>() && !prov::modeFromName(wf["mode"] | "", modeEnum))
      return otgErr("โหมด Wi-Fi ไม่ถูกต้อง (auto / ap / sta)");
    s.wifiMode = modeEnum;
    const char* apS = wf["ap_ssid"] | "";
    const char* apP = wf["ap_pass"] | "";
    if (strlen(apS)) s.apSsid = apS;
    if (strlen(apP)) s.apPass = apP;
    if (s.apSsid.length() == 0) s.apSsid = "MB-" + prov::randomHex(8);
    if (s.apPass.length() == 0) s.apPass = prov::randomPass(16);
    s.apHidden = wf["hidden"] | cfg::AP_HIDDEN_DEFAULT;
    const char* stS = wf["sta_ssid"] | "";
    const char* stP = wf["sta_pass"] | "";
    if (strlen(stS)) s.staSsid = stS;
    if (strlen(stP)) s.staPass = stP;
    if (s.wifiMode == prov::MODE_AP) { s.staSsid = ""; s.staPass = ""; }  // AP-only: drop the STA config
    if (s.wifiMode == prov::MODE_STA && s.staSsid.length() == 0)
      return otgErr("ต้องระบุชื่อ Wi-Fi ที่จะให้กล่องเชื่อม (sta_ssid)");
    if (!prov::ready) s.token = prov::randomHex(32);
    if (!prov::saveSecrets(s)) return otgErr("ค่า Wi-Fi ไม่ถูกต้อง หรือบันทึกไม่สำเร็จ");
    StaticJsonDocument<768> d;
    otgFillStatus(d);
    d["ap"]["pass"] = prov::cur.apPass;  // the app must store it: the AP password may be auto-generated
    d["token"] = prov::cur.token;
    d["reboot"] = true;
    otgSendDoc(d);
    delay(100);
    ESP.restart();
    return;
  }

  if (!strcmp(cmd, "factory_reset")) {
    if (prov::ready) {
      String tok = in["token"] | "";
      if (!tokenEquals(tok)) return otgErr("token ไม่ถูกต้อง (การรีเซ็ตกล่องที่ตั้งค่าแล้วต้องใช้ token ปัจจุบัน)");
    }
    prov::wipe();
    StaticJsonDocument<128> d;
    d["ok"] = true;
    d["reboot"] = true;
    otgSendDoc(d);
    delay(100);
    ESP.restart();
    return;
  }

  if (!strcmp(cmd, "exit")) {  // leave the service window and boot normally
    StaticJsonDocument<128> d;
    d["ok"] = true;
    d["reboot"] = true;
    otgSendDoc(d);
    delay(100);
    ESP.restart();
    return;
  }

  otgErr("ไม่รู้จักคำสั่ง");
}

// Service loop. A factory device waits forever (it cannot do anything else yet); a provisioned
// device returns after cfg::OTG_WINDOW_MS so normal boot can continue.
static void otgService() {
  otgBuf = "";
  String line;
  const bool waitForever = !prov::ready;
  const uint32_t t0 = millis();
  uint32_t lastEvt = 0;
  for (;;) {
    if (otgPollLine(line)) {  // provision / factory_reset / exit restart the device inside
      otgHandleLine(line);
      continue;
    }
    const uint32_t now = millis();
    if (now - lastEvt >= 1000) { otgEvt("otg-ready"); lastEvt = now; }  // app may open the port late (most boards auto-reset on open)
    if (!waitForever && now - t0 >= cfg::OTG_WINDOW_MS) return;  // nobody came: boot normally
    yield();
  }
}

// ------------------------------------------------------------------ Wi-Fi bring-up
// Wi-Fi role chosen at OTG provisioning time:
//   auto (default) = own AP + join the user's Wi-Fi (AP+STA): the app can always reach the box
//                    over its own AP, while the box is ALSO reachable on the home network.
//   ap             = own AP only (ตัวส่ง)
//   sta            = join the user's Wi-Fi only (ตัวรับ)
static void setupWifi() {
  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  const bool wantSta = prov::ready && prov::cur.wifiMode != prov::MODE_AP && prov::cur.staSsid.length() > 0;
  const bool wantAp = prov::ready && prov::cur.wifiMode != prov::MODE_STA;
  if (wantSta && wantAp) WiFi.mode(WIFI_AP_STA);
  else if (wantSta) WiFi.mode(WIFI_STA);
  else WiFi.mode(WIFI_AP);
  if (wantAp) {
    WiFi.softAPConfig(IPAddress(192, 168, 4, 1), IPAddress(192, 168, 4, 1), IPAddress(255, 255, 255, 0));
    WiFi.softAP(prov::cur.apSsid.c_str(), prov::cur.apPass.c_str(), cfg::WIFI_CHANNEL, prov::cur.apHidden, cfg::WIFI_MAX_CLIENTS);
  }
  if (wantSta) WiFi.begin(prov::cur.staSsid.c_str(), prov::cur.staPass.c_str());
}

void setup() {
  Serial1.begin(115200);  // debug on GPIO2 (UART0 is used by K-Line)
  Serial1.printf("\nMotorBoy ECU %s\n", cfg::versionString());
  prov::loadSecrets();
  // First-time setup and service/reset happen over the USB port (OTG from the app).
  // UART0 is still on the USB pins here; kline.begin() below re-begins it at 10400 bps
  // and swaps it to the K-Line pins, which ends USB communication until the next reboot.
  Serial.begin(cfg::OTG_BAUD);
  otgService();  // returns only when the window expired on a provisioned device
  Serial.end();
  if (!LittleFS.begin()) {
    LittleFS.format();
    LittleFS.begin();
  }
  liveData.load();
  setupWifi();
  kline.begin();
  FlashJob::hook = serveIdle;
  FlashJob::batteryHook = jobBatteryOk;

  server.collectHeaders("X-MotorBoy-App");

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
  job.step();
  if (!job.busy()) livePoll();
  // Auto-detect: once the box has joined the user's Wi-Fi, advertise it there too
  // (the app finds "motorboy-<id>.local"; the box's own AP needs no discovery).
  if (!mdnsUp && prov::ready && prov::cur.wifiMode != prov::MODE_AP &&
      prov::cur.staSsid.length() > 0 && WiFi.status() == WL_CONNECTED) {
    String host = prov::cur.apSsid;
    host = host.startsWith("MB-") ? "motorboy-" + host.substring(3) : "motorboy";
    mdnsUp = MDNS.begin(host.c_str());
    if (mdnsUp) MDNS.addService("http", "tcp", 80);
  }
  if (mdnsUp) MDNS.update();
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

    <div class="card hide" id="ota-card">
      <div class="lbl">OTA · อัปเดตผ่านแอป</div>
      <div class="desc" id="ota-note">ยังไม่ได้ตรวจ</div>
      <div class="desc mono" id="ota-prog"></div>
      <button class="btn btn-out" id="btn-ota-check" type="button">ตรวจไฟล์อัปเดต</button>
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
      <button class="btn btn-cy" id="btn-write" type="button" disabled>WRITE ECU FLASH</button>
      <button class="btn btn-out" id="btn-read-ecu" type="button">READ / BACKUP ECU (.BIN)</button>
      <button class="btn btn-out" id="btn-save-upload" type="button" disabled>SAVE UPLOADED FILE (.BIN)</button>
      <button class="btn btn-out-red" id="btn-recovery" type="button" disabled>RECOVERY (SAFE-SPEED)</button>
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
    downloadPath: (which) => '/api/download?f=' + which,
    // firmware key -> UI key. Edit if livemap.json renames channels.
    keyMap: { rpm: 'rpm', tps: 'tps', bat: 'bat', ect: 'ect', o2: 'o2', ign: 'ign', inj: 'inj' },
  };
})();

/* =====================================================================
 * DEMO — offline simulator with the same method shapes as ECU_ADAPTER.
 * Used on file:// or after repeated link failures. Values are fake.
 * ===================================================================== */
const DEMO = (() => {
  const t0 = Date.now();
  let connected = false, liveOn = false, file = null, checked = null;
  let job = { kind: 'none', state: 'idle', stage: '', pct: 0, done: 0, total: 0, msg: '' };
  let timer = null;
  let dtcCodes = [{ code: 12, active: true }, { code: 37, active: false }];
  const KB_OK = [32, 48, 64, 96, 128, 192, 256, 384];
  const wait = (ms, v) => new Promise(r => setTimeout(() => r(v), ms));
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

  function runJob(kind, msg) {
    job = { kind, state: 'running', stage: 'simulate', pct: 0, done: 0, total: 100, msg };
    clearInterval(timer);
    timer = setInterval(() => {
      job.pct = clamp(job.pct + 4, 0, 100); job.done = job.pct;
      if (job.pct >= 100) { clearInterval(timer); job.state = 'done'; job.msg = 'SIMULATION: เสร็จ (ไม่มีการเขียน ECU จริง)'; }
    }, 300);
  }

  return {
    name: 'demo',
    init: () => '',
    hasToken: () => true,
    status: () => wait(80, {
      link: { ecu: connected, id: connected ? '8E1A002C' : '', live: liveOn, ok: 1, err: 0, rtt: 42 },
      job: { ...job }, files: { upload: file ? file.size : 0 },
    }),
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
  const v = batteryV();
  const safe = batterySafe();
  $('safe-card').classList.toggle('lock', !safe);
  $('safe-txt').className = 'big ' + (safe ? 'g' : 'r');
  $('safe-txt').textContent = v == null ? 'NO LIVE DATA' : (safe ? 'SAFE' : 'LOW BATT LOCK');
  $('safe-v').innerHTML = (v == null ? '--' : v.toFixed(1)) + '<small>V</small>';
  const fi = S.fileInfo;
  const ready = !!(fi && fi.sizeOk && fi.valid && S.connected && safe && !jobRunning());
  $('btn-write').disabled = !ready;
  $('btn-read-ecu').disabled = !(S.connected && !jobRunning());
  $('btn-read').disabled = !S.connected;
  $('btn-recovery').disabled = !(S.connected && !jobRunning());
  $('btn-save-upload').disabled = !(S.connected && S.fileLoaded);
  $('btn-clear').disabled = !(S.connected && S.dtcRead);
  const fi2 = S.fileInfo;
  $('btn-ck').disabled = !S.fileLoaded || jobRunning();
  $('btn-ck').textContent = 'CHECK (' + (ckAlgo === 'auto' ? 'AUTO' : 'SUM' + ckAlgo) + ')';
  $('btn-fix').disabled = !(S.fileLoaded && fi2 && fi2.sizeOk && !fi2.valid) || jobRunning();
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
  $('btn-abort').classList.toggle('hide', job.state !== 'running');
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

/* ---------- OTA (Android app only; the APK provides window.MotorBoyNative) ----------
 * The APK calls window.MOTORBOY.PROJECT.GARAGE.nativeEvent('ota', json) for progress. */
let otaTimer = null;
function otaInfo() {
  try { return JSON.parse(window.MotorBoyNative.otaInfo()); } catch (e) { return null; }
}
function otaRender(i) {
  if (!i) return;
  const parts = [];
  if (!i.enabled) parts.push('ยังไม่ได้ตั้งค่า URL อัปเดต (MB_OTA_URL)');
  else if (i.version) parts.push('เวอร์ชันที่โหลดไว้: ' + i.version);
  if (i.fwReady) parts.push('Firmware พร้อม');
  if (i.fsReady) parts.push('UI พร้อม');
  $('ota-note').textContent = parts.join(' · ') || 'ยังไม่มีไฟล์อัปเดต';
  $('btn-ota-check').disabled = !i.enabled || S.otaRunning;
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
async function act(label, fn) {
  try {
    const r = await fn();
    if (r && r.ok === false) throw new Error(r.error || 'failed');
    return r;
  } catch (e) {
    log(label + ' ล้มเหลว: ' + e.message, 'e');
    throw e;
  }
}

async function connectEcu() {
  try {
    await act('CONNECT', () => S.backend.connect());
    await act('LIVE', () => S.backend.liveMode(true));
    log('เชื่อมต่อ ECU แล้ว', 's');
  } catch (e) {}
}

async function downloadFile(which) {
  const path = S.backend.downloadPath(which);
  const name = 'motorboy_' + which + '.bin';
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
  if (window.MotorBoyNative) { initNativeOta(); }
  else if (!tok && !hasNative) log('ไม่พบ token: หน้านี้ใช้ได้เฉพาะในแอป MotorBoy', 'w');

  document.querySelectorAll('.tab').forEach(t => t.addEventListener('click', () => setView(t.dataset.v)));
  $('pill').addEventListener('click', () => { if (!S.connected) connectEcu(); });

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
  $('btn-recovery').addEventListener('click', async () => {
    if (!confirm('เริ่มกู้ชีพกล่อง (Safe-Speed)? ห้ามปิดสวิตช์กุญแจระหว่างทำงาน')) return;
    try {
      await act('RECOVERY', () => S.backend.startFlash(true));
      log('เริ่มกู้ชีพกล่อง (Safe-Speed)', 'w');
      pollStatus();
    } catch (e) {}
  });
  $('btn-scan').addEventListener('click', startHealthScan);
  $('btn-abort').addEventListener('click', async () => {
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
.pio/build/nodemcuv2_demo/{firmware.bin,littlefs.bin} into firmware/demo/ and writes
firmware/demo/manifest.json (via make_ota_manifest.py). The app downloads that manifest
from the raw GitHub URL in gradle.properties (MB_OTA_URL).

Refuses to change a binary while the version stays the same: the app skips a manifest
whose version it already has, so the change would never reach the phone.

    python3 tools/publish_demo.py --base-url https://raw.githubusercontent.com/OWNER/REPO/BRANCH/firmware/demo
"""
import argparse
import filecmp
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
FW = os.path.join(ROOT, "ecu_src", "ESP8266_Firmware")
BUILD = os.path.join(FW, ".pio", "build", "nodemcuv2_demo")
OUT = os.path.join(ROOT, "firmware", "demo")


def demo_version():
    txt = open(os.path.join(FW, "platformio.ini"), encoding="utf-8").read()
    sec = re.search(r"^\[env:nodemcuv2_demo\]([\s\S]*?)(?=^\[|\Z)", txt, re.M)
    if not sec:
        sys.exit("platformio.ini has no [env:nodemcuv2_demo]")
    m = re.search(r'MOTORBOY_VERSION=\\"([^\\"]+)\\"', sec.group(1))
    if not m:
        sys.exit("MOTORBOY_VERSION not found in [env:nodemcuv2_demo]")
    return m.group(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", required=True)
    a = ap.parse_args()

    fw_bin = os.path.join(BUILD, "firmware.bin")
    fs_bin = os.path.join(BUILD, "littlefs.bin")
    for p in (fw_bin, fs_bin):
        if not os.path.isfile(p):
            sys.exit("missing build output: %s (run pio first)" % p)

    version = demo_version()
    manifest = os.path.join(OUT, "manifest.json")
    if os.path.isfile(manifest):
        old = json.load(open(manifest, encoding="utf-8"))
        old_bin = os.path.join(OUT, "firmware.bin")
        if old.get("version") == version and os.path.isfile(old_bin) and not filecmp.cmp(old_bin, fw_bin, shallow=False):
            sys.exit("firmware changed but version is still %s: bump MOTORBOY_VERSION in platformio.ini" % version)

    os.makedirs(OUT, exist_ok=True)
    shutil.copy2(fw_bin, os.path.join(OUT, "firmware.bin"))
    shutil.copy2(fs_bin, os.path.join(OUT, "littlefs.bin"))
    tool = os.path.join(HERE, "make_ota_manifest.py")
    subprocess.run([sys.executable, tool, "--version", version, "--base-url", a.base_url,
                    "--firmware", os.path.join(OUT, "firmware.bin"),
                    "--filesystem", os.path.join(OUT, "littlefs.bin"),
                    "--out", manifest], check=True)
    print("published demo firmware %s to firmware/demo/" % version)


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


def load_or_create_build(pkg_dir, args):
    """Per-build values. Only the OTA manifest URL: no Wi-Fi secret or token."""
    info_path = os.path.join(pkg_dir, "BUILD_INFO.json")
    saved = {}
    if os.path.isfile(info_path) and not args.new_secrets:
        try:
            with open(info_path, "r", encoding="utf-8") as f:
                saved = json.load(f)
            log("re-using OTA URL from existing BUILD_INFO.json")
        except (OSError, ValueError):
            saved = {}
    ota = (args.ota_url if args.ota_url is not None else saved.get("OTA_URL", "")).strip()
    # the value is written into gradle.properties and Kotlin source: no quotes, spaces or backslashes
    if not re.fullmatch(r"|https://[^\s\"'\\]+", ota):
        raise SystemExit("--ota-url must be an https:// URL without spaces, quotes or backslashes")
    return {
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
    return written


def write_build_info(pkg_dir, ctx):
    with open(os.path.join(pkg_dir, "BUILD_INFO.json"), "w", encoding="utf-8") as f:
        json.dump(ctx, f, indent=2)
    txt = (
        "MotorBoy ECU Ecosystem V%(VERSION)s  (generated %(when)s)\n"
        "----------------------------------------------------------\n"
        "OTA manifest: %(OTA)s\n\n"
        "First-time setup: connect the box to the phone with an OTG cable and run the\n"
        "MotorBoy app (see PROVISIONING_OTG.md). The box generates its own Wi-Fi name,\n"
        "password and app token during setup - nothing secret is written at build time.\n"
    ) % dict(ctx, when=datetime.now().strftime("%Y-%m-%d %H:%M"), OTA=ctx["OTA_URL"] or "(disabled)")
    with open(os.path.join(pkg_dir, "BUILD_INFO.txt"), "w", encoding="utf-8") as f:
        f.write(txt)


def self_check(pkg_dir):
    """Static sanity checks on the generated tree."""
    problems = []
    for rel in list(FILES):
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
    ap.add_argument("--new-secrets", action="store_true", help="ignore saved BUILD_INFO.json (kept for compatibility; no secret is generated at build time)")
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

    log("done.")


if __name__ == "__main__":
    main()
