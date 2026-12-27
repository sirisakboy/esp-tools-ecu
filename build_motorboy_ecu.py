#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_motorboy_ecu.py  --  MotorBoy ECU Ecosystem V4.1 builder
==============================================================

Creates the full project tree, injects unique secrets (hidden SSID, Wi-Fi password,
app token) into BOTH the ESP8266 firmware and the Android app, packs everything
into MotorBoy_ECU_Ecosystem_V4.1.zip and (optionally) builds / uploads it.

    python build_motorboy_ecu.py                       # generate folder + .zip
    python build_motorboy_ecu.py --build               # + pio run / buildfs / gradle assembleRelease
    python build_motorboy_ecu.py --build --upload      # + flash the ESP8266 (firmware + LittleFS)
    python build_motorboy_ecu.py --upload --port COM5  # explicit serial port

Secrets are stored in <out>/MotorBoy_ECU_Ecosystem_V4.1/BUILD_INFO.json and are re-used on
the next run (so already-flashed boards keep matching the app). Use --new-secrets to rotate.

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

ค่าลับ (SSID / รหัสผ่าน / Token) ถูกสุ่มโดย `build_motorboy_ecu.py` และฝังตรงกันทั้งสองฝั่ง
ดูที่ `BUILD_INFO.txt` — **ห้ามเผยแพร่**

## 1) ฮาร์ดแวร์

```
ESP8266 GPIO15 (TX)  ──► K-Line transceiver TXD  (L9637D / MC33290 / วงจรเทียบเท่า)
ESP8266 GPIO13 (RX)  ◄── K-Line transceiver RXD
K-Line transceiver K ──► ขา K-Line ของ ECU Honda (ขั้วต่อ DLC)
12V รถ ──► บั๊กคอนเวอร์เตอร์ ──► 5V/3.3V ให้ ESP8266 และ transceiver, GND ร่วมกัน
```

* ตัว transceiver ส่ง Echo ของ TX กลับมาที่ RX (`cfg::ECHO_EXPECTED = true`) เฟิร์มแวร์ตรวจ Echo ทุกเฟรม
* GPIO15 ต้องเป็น LOW ตอนบูต ECU อาจเห็นพัลส์ต่ำสั้น ๆ ตอนจ่ายไฟ — ควรจ่ายไฟบอร์ดให้บูตเสร็จก่อนต่อสาย K
* ใช้ `Serial1` (GPIO2) เป็นช่อง Debug เพราะ UART0 ถูกใช้โดย K-Line

## 2) ESP8266 Firmware

```bash
cd ESP8266_Firmware
pio run -t upload          # เฟิร์มแวร์
pio run -t uploadfs        # เว็บ UI (LittleFS: data/)
```

* Wi-Fi: Hidden SSID, WPA2, ช่อง 6, สูงสุด 2 เครื่อง, IP `192.168.4.1`
* ความปลอดภัย: **ทุก Request** (รวมไฟล์สถิตและ `/update`) ต้องมี Header `X-MotorBoy-App: <token>`
  (หรือ `X-MotorBoy-Token` / `?token=`) มิฉะนั้นตอบ `403 Forbidden` — เปิดจากเบราว์เซอร์ทั่วไปจึงใช้ไม่ได้
* Wake-up: ไบต์ `0x00` ที่ 129 baud = 69.8 ms LOW ตามด้วย ~120 ms HIGH แล้วกลับ 10400 bps
  จากนั้น `FE 04 72 8C` → `72 05 00 F0 99`
* Live data: Table `0x11` / `0x17` (RPM, TPS, BAT, ECT, O2, IGN, INJ) — ตัวแปลงค่าปรับได้ผ่าน `POST /api/map`
  (เก็บใน `/livemap.json`) โดยไม่ต้องแฟลชเฟิร์มแวร์ใหม่
* Flash: Auto-Detect ขนาดไฟล์ 32/48/64/96/128/192/256/384 KB, ตรวจเทียบขนาดกับ ECU,
  Checksum อัตโนมัติ (SUM16 / SUM32 complement — เลือกจากไฟล์ `/backup_orig.bin` ถ้ามี)
* ก่อนแฟลชครั้งแรกระบบสำรองไฟล์เดิมไว้ที่ `/backup_orig.bin` อัตโนมัติ
* Recovery Mode: เขียน `/backup_orig.bin` กลับด้วยบล็อก 64 ไบต์ มี gap ระหว่างไบต์ 2 ms และ retry 6 ครั้ง
* บล็อกแฟลชเมื่อแบตรถ ≤ 11.5 V หรือไม่มีข้อมูลสดจาก ECU
* OTA: `POST /update` แบบ multipart — ฟิลด์ `firmware` = สเก็ตช์, ฟิลด์ `filesystem` = ภาพ LittleFS

### โปรโตคอลที่ต้องยืนยันกับ ECU รุ่นของคุณ

คำสั่งวินิจฉัยมาตรฐาน (init / Table / DTC) อยู่ใน `include/config.h` ส่วนคำสั่งอ่าน-เขียน Flash
(`0x7B` session, `0x7C` read block, `0x7D` write block) เป็น **MotorBoy block protocol** ที่ต้องตรงกับ
Kernel/Bootloader ที่รันอยู่บน ECU เป้าหมาย และ offset/สเกลของข้อมูลสด (`include/livemap.h`) เป็นค่าเริ่มต้น
ควรเทียบกับ ECU จริงบนโต๊ะทดสอบก่อนใช้งานกับรถลูกค้า ทุกค่าเปลี่ยนได้ที่ไฟล์ config เดียว

## 3) Android App

```bash
cd Android_App_Kotlin
gradle wrapper --gradle-version 8.7     # ครั้งแรกเท่านั้น (สร้าง gradlew)
./gradlew assembleRelease
# APK: app/build/outputs/apk/release/app-release.apk
```

* Android 8–9: `WifiConfiguration` + `BroadcastReceiver` · Android 10+: `WifiNetworkSpecifier` + `bindProcessToNetwork`
* ผู้ใช้ไม่ต้องกรอกรหัสผ่าน (ฝังใน `BuildConfig`)
* WebView ฉีด `X-MotorBoy-App` ให้ทุก GET ผ่าน `shouldInterceptRequest` และหน้าเว็บแนบ Header เองสำหรับ POST;
  โดเมนอื่นถูกบล็อกทั้งหมด
* Dual-OTA: เมื่อมีเน็ต แอปโหลด `manifest.json` + ไฟล์ `.bin` (ตรวจ SHA-256) เก็บในเครื่อง แล้วยิงเข้า `/update`
  เมื่อเชื่อมกล่อง (ออฟไลน์) — ตั้งค่า `MB_OTA_URL` ใน `gradle.properties`

## 4) UI 3 ชั้น (MotorBoy Central V4.1 Balanced)

| ชั้น | ไฟล์ | เนื้อหา |
|---|---|---|
| L1 CORE | `data/central.css` | โทเคนสี, สเกลตัวอักษร 40/30/16, กริด 8px, โมชัน 280ms |
| L2 ADAPTER | `data/adapter.js` | `MOTORBOY.PROJECT.GARAGE`, One Face Rule, Universal Guard, Cue dots, Beacon, Haptics, Heartbeat |
| L3 SKIN | `data/skin-garage.css` | สีเสริม `#FF8C00` / `#8E9BAE` และคอมโพเนนต์งานช่าง |

จุดสัญญาณ 7px (ขอบบน): เวลา (ส้มกะพริบหลัง 23:00) · แบตรถ (ฟ้า >12.1V / ส้ม / แดง ≤11.5V) ·
แบตมือถือ (ฟ้า >35% / ส้ม / แดง ≤15%) · การเชื่อมต่อ (กะพริบ→นิ่งฟ้า)

ลูกเล่นวิศวกรรม: **K-Line Heartbeat** — เส้นชีพจรวาดจากเวลาตอบกลับจริงของ ECU (เงียบ = เส้นนิ่ง,
ตอบไว = เต้นสม่ำเสมอสูง, ตอบช้า = เตี้ยสีม่วง) และ **Tactile Progress** — แรงสั่น/จังหวะแสงเปลี่ยนที่ 25/50/75/100%

## ข้อควรระวัง

การแฟลช ECU มีความเสี่ยงทำให้กล่องเสียหาย ใช้เฉพาะกับกล่องและรถที่คุณมีสิทธิ์ดัดแปลงตามกฎหมายท้องถิ่น
ต่อแบตเตอรี่/เครื่องชาร์จคงที่ทุกครั้ง และทดสอบบนกล่องสำรองก่อนเสมอ
''',
    'Android_App_Kotlin/.gitignore': r'''.gradle/
build/
local.properties
.idea/
*.iml
gradle.properties
''',
    'Android_App_Kotlin/build.gradle.kts': r'''plugins {
    id("com.android.application") version "8.5.2" apply false
    id("org.jetbrains.kotlin.android") version "1.9.24" apply false
}
''',
    'Android_App_Kotlin/gradle.properties': r'''org.gradle.jvmargs=-Xmx2048m -Dfile.encoding=UTF-8
android.useAndroidX=true
kotlin.code.style=official
android.nonTransitiveRClass=true

# ---- MotorBoy secrets (generated by build_motorboy_ecu.py, must match the ESP8266 firmware) ----
MB_SSID=@@SSID@@
MB_PASS=@@PASS@@
MB_TOKEN=@@TOKEN@@
# Manifest JSON for internet OTA download (leave empty to disable). See README.
MB_OTA_URL=@@OTA_URL@@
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
    'Android_App_Kotlin/.github/workflows/android.yml': r'''name: Build MotorBoy Android App
on:
  workflow_dispatch:
  push:
    paths: ["**"]
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-java@v4
        with:
          distribution: temurin
          java-version: "17"
      - uses: android-actions/setup-android@v3
      - uses: gradle/actions/setup-gradle@v3
        with:
          gradle-version: "8.7"
      - run: gradle assembleRelease --no-daemon
      - uses: actions/upload-artifact@v4
        with:
          name: MotorBoyECU-apk
          path: app/build/outputs/apk/release/*.apk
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

        buildConfigField("String", "MB_SSID", "\"${prop("MB_SSID")}\"")
        buildConfigField("String", "MB_PASS", "\"${prop("MB_PASS")}\"")
        buildConfigField("String", "MB_TOKEN", "\"${prop("MB_TOKEN")}\"")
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
    'Android_App_Kotlin/app/src/main/java/com/motorboy/ecu/Ecu.kt': r'''package com.motorboy.ecu

import android.net.Network
import java.net.HttpURLConnection
import java.net.URL

/** Shared access point to the ESP8266 (always through the bound Wi-Fi network). */
object Ecu {
    const val HOST = "192.168.4.1"
    const val BASE = "http://192.168.4.1"
    const val HEADER = "X-MotorBoy-App"

    @Volatile
    var network: Network? = null

    /** Opens a connection to the ECU with the app-exclusive secret header attached. */
    fun open(path: String, connectTimeout: Int = 6000, readTimeout: Int = 20000): HttpURLConnection {
        val url = URL(BASE + path)
        val conn = (network?.openConnection(url) ?: url.openConnection()) as HttpURLConnection
        conn.setRequestProperty(HEADER, BuildConfig.MB_TOKEN)
        conn.connectTimeout = connectTimeout
        conn.readTimeout = readTimeout
        return conn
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
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import org.json.JSONObject

class MainActivity : AppCompatActivity() {

    private lateinit var web: WebView
    private lateinit var overlay: LinearLayout
    private lateinit var status: TextView
    private lateinit var spinner: ProgressBar
    private lateinit var retry: Button

    private lateinit var wifi: WifiConnector
    private lateinit var ota: OtaManager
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
        }
        root.addView(overlay, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        setContentView(root)

        wifi = WifiConnector(this)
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

    private fun startWifi() {
        wifi.connect { state, detail ->
            when (state) {
                WifiConnector.State.CONNECTING -> status.text = getString(R.string.connecting)
                WifiConnector.State.CONNECTED -> onConnected()
                WifiConnector.State.LOST -> if (!pageLoaded) showFailure(getString(R.string.failed) + " ($detail)")
                WifiConnector.State.FAILED -> showFailure(getString(R.string.failed) + " ($detail)")
            }
        }
    }

    private fun onConnected() {
        status.text = getString(R.string.connected)
        overlay.visibility = View.GONE
        if (!pageLoaded) {
            web.loadUrl(Ecu.BASE + "/", mapOf(Ecu.HEADER to BuildConfig.MB_TOKEN))
        } else {
            web.reload()
        }
    }

    private fun showFailure(msg: String) {
        overlay.visibility = View.VISIBLE
        spinner.visibility = View.GONE
        retry.visibility = View.VISIBLE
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
        wifi.disconnect()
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
    fun token(): String = BuildConfig.MB_TOKEN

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
        if (uri.host != Ecu.HOST) return reply(403, "Blocked", "blocked")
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
        request.url.host != Ecu.HOST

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
 * The user never types the password; it is baked into BuildConfig.
 */
class WifiConnector(
    context: Context,
    private val ssid: String = BuildConfig.MB_SSID,
    private val pass: String = BuildConfig.MB_PASS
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
        timeout?.let { main.removeCallbacks(it) }
        cm.bindProcessToNetwork(n)
        Ecu.network = n
        post(State.CONNECTED, ssid)
    }

    // ------------------------------------------------------------ Android 10+
    @RequiresApi(Build.VERSION_CODES.Q)
    private fun connectModern() {
        val specifier = WifiNetworkSpecifier.Builder()
            .setSsid(ssid)
            .setWpa2Passphrase(pass)
            .setIsHiddenSsid(true)
            .build()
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
                if (info.isConnected) {
                    if (wifi.connectionInfo?.ssid == quoted) tryBind(0)
                } else if (info.state == NetworkInfo.State.DISCONNECTED && Ecu.network != null) {
                    Ecu.network = null
                    post(State.LOST, ssid)
                }
            }
        }
        receiver = rx
        ContextCompat.registerReceiver(ctx, rx, filter, ContextCompat.RECEIVER_NOT_EXPORTED)

        val conf = WifiConfiguration().apply {
            SSID = quoted
            preSharedKey = "\"$pass\""
            hiddenSSID = true
            status = WifiConfiguration.Status.ENABLED
            allowedKeyManagement.set(WifiConfiguration.KeyMgmt.WPA_PSK)
            allowedProtocols.set(WifiConfiguration.Protocol.RSN)
            allowedPairwiseCiphers.set(WifiConfiguration.PairwiseCipher.CCMP)
            allowedGroupCiphers.set(WifiConfiguration.GroupCipher.CCMP)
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
        // Already attached? (receiver only fires on changes)
        if (wifi.connectionInfo?.ssid == quoted) tryBind(0)
    }

    @Suppress("DEPRECATION")
    private fun tryBind(attempt: Int) {
        val n = cm.allNetworks.firstOrNull {
            cm.getNetworkCapabilities(it)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true
        }
        if (n != null) {
            bound(n)
        } else if (attempt < 8) {
            main.postDelayed({ tryBind(attempt + 1) }, 400)
        }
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
    <string name="app_name">MotorBoy ECU</string>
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

[env:d1_mini]
board = d1_mini

[env:esp12e]
board = esp12e
''',
    'ESP8266_Firmware/data/adapter.js': r'''/* ==========================================================================
   MotorBoy GARAGE  --  L2 ADAPTER
   Namespace: MOTORBOY.PROJECT.GARAGE
   - One Face Rule (#motorboy exists exactly once)
   - Universal Guard (NEVER_BLOCK, 48px assistant dodge @100px, 3000ms toast)
   - Calm Technology cue dots (7px): clock / car battery / phone battery / link
   - Sequential Action Beacon
   - Tactile progress + micro-haptics (25 / 50 / 75 / 100)
   - K-Line Heartbeat waveform (driven by REAL ECU answer timing)
   ========================================================================== */
(function (w, d) {
  'use strict';
  var MB = (w.MOTORBOY = w.MOTORBOY || {});
  MB.PROJECT = MB.PROJECT || {};
  if (MB.PROJECT.GARAGE) return;
  var G = (MB.PROJECT.GARAGE = {});

  var CFG = {
    NEVER_BLOCK: ['[data-never-block]'],
    ASSIST_SIZE: 48,
    DODGE_PX: 100,
    TOAST_MS: 3000,
    CAR_READY_V: 12.1,
    CAR_CRIT_V: 11.5,
    PHONE_READY: 35,
    PHONE_CRIT: 15,
    NIGHT_FROM: 23,
    NIGHT_TO: 5
  };
  G.config = CFG;

  /* ---------------------------------------------------------------- events */
  var handlers = {};
  G.on = function (n, f) { (handlers[n] = handlers[n] || []).push(f); };
  G.emit = function (n, p) { (handlers[n] || []).forEach(function (f) { try { f(p); } catch (e) { /* isolate */ } }); };

  /* --------------------------------------------------------- One Face Rule */
  function oneFace() {
    var all = d.querySelectorAll('#motorboy');
    for (var i = 1; i < all.length; i++) all[i].parentNode.removeChild(all[i]);
    var el = all[0];
    if (!el) { el = d.createElement('div'); el.id = 'motorboy'; d.body.appendChild(el); }
    return el;
  }
  G.root = null;

  /* ---------------------------------------------------------------- native */
  var N = function () { return w.MotorBoyNative || null; };
  G.token = function () { var n = N(); try { return n && n.token ? n.token() : ''; } catch (e) { return ''; } };
  G.isNative = function () { return !!N(); };

  /* ---------------------------------------------------------------- haptics */
  var PATTERNS = {
    tick25: [18], tick50: [18, 50, 18], tick75: [18, 50, 18, 50, 18],
    tick100: [140], ok: [30], warn: [40, 60, 40], fail: [200, 80, 200], hold: [12]
  };
  G.haptic = function (name) {
    var p = PATTERNS[name] || PATTERNS.ok;
    try {
      var n = N();
      if (n && n.vibrate) n.vibrate(p.join(','));
      else if (w.navigator && navigator.vibrate) navigator.vibrate(p);
    } catch (e) { /* ignore */ }
  };

  /* ---------------------------------------------------------- cue strip */
  var cues = {};
  var cueText = {
    clock: { idle: 'เวลาปกติ', night: 'ดึกแล้ว ระวังความล้า' },
    car: { idle: 'ยังไม่มีข้อมูลแบตรถ', ok: 'แบตรถพร้อม', warn: 'แบตรถเริ่มต่ำ', crit: 'แบตรถวิกฤต ห้ามแฟลช' },
    phone: { idle: 'ยังไม่ทราบแบตมือถือ', ok: 'แบตมือถือพร้อม', warn: 'แบตมือถือเริ่มต่ำ', crit: 'แบตมือถือวิกฤต' },
    link: { idle: 'ยังไม่เชื่อมต่อ', seek: 'กำลังจับสัญญาณ', ok: 'ท่อข้อมูลเสถียร', lost: 'สัญญาณหลุด' }
  };
  function buildCues() {
    var bar = d.createElement('div');
    bar.className = 'mb-cues';
    bar.setAttribute('role', 'status');
    ['clock', 'car', 'phone', 'link'].forEach(function (k) {
      var c = d.createElement('i');
      c.className = 'mb-cue';
      c.dataset.cue = k;
      c.dataset.state = 'idle';
      bar.appendChild(c);
      cues[k] = c;
    });
    d.body.appendChild(bar);
  }
  var cueState = {};
  function setCue(name, state, textKey) {
    var c = cues[name];
    if (!c) return;
    var vis = state === 'lost' ? 'warn' : state;
    cueState[name] = textKey || state;
    if (c.dataset.state !== vis) c.dataset.state = vis;
    var t = (cueText[name] && cueText[name][textKey || state]) || '';
    c.setAttribute('aria-label', t);
    c.title = t;
  }
  G.setCue = setCue;

  function tickClock() {
    var h = new Date().getHours();
    var night = h >= CFG.NIGHT_FROM || h < CFG.NIGHT_TO;
    setCue('clock', night ? 'night' : 'idle');
  }
  G.setCarVoltage = function (v) {
    if (v == null || isNaN(v)) return setCue('car', 'idle');
    G.carVoltage = v;
    setCue('car', v <= CFG.CAR_CRIT_V ? 'crit' : (v > CFG.CAR_READY_V ? 'ok' : 'warn'));
    G.carBlocked = v <= CFG.CAR_CRIT_V;
  };
  G.setPhoneBattery = function (pct, charging) {
    if (pct == null || isNaN(pct)) return setCue('phone', 'idle');
    G.phonePct = pct;
    setCue('phone', pct > CFG.PHONE_READY ? 'ok' : (pct > CFG.PHONE_CRIT ? 'warn' : 'crit'));
  };
  G.setLink = function (s) { setCue('link', s === 'seek' ? 'seek' : s, s); };

  G.cueSummary = function () {
    var out = [];
    if (cueState.car === 'crit') out.push('แบตรถวิกฤต ห้ามแฟลช');
    else if (cueState.car === 'warn') out.push('แบตรถเริ่มต่ำ');
    if (cueState.phone === 'crit') out.push('แบตมือถือวิกฤต');
    if (cueState.clock === 'night') out.push('ดึกแล้ว พักสายตาสักครู่');
    return out.join(' / ');
  };

  function phoneBatteryFallback() {
    if (N() || !navigator.getBattery) return;
    navigator.getBattery().then(function (b) {
      var up = function () { G.setPhoneBattery(Math.round(b.level * 100), b.charging); };
      up();
      b.addEventListener('levelchange', up);
      b.addEventListener('chargingchange', up);
    }).catch(function () { /* unsupported */ });
  }

  /* ---------------------------------------------------- Universal Guard */
  function nbRects() {
    var out = [];
    CFG.NEVER_BLOCK.forEach(function (sel) {
      d.querySelectorAll(sel).forEach(function (el) {
        if (el.offsetParent === null && getComputedStyle(el).position !== 'fixed') return;
        var r = el.getBoundingClientRect();
        if (r.width < 1 || r.height < 1) return;
        if (r.bottom < -100 || r.top > w.innerHeight + 100) return;
        out.push(r);
      });
    });
    return out;
  }
  function gap(a, b) {
    var dx = Math.max(b.left - a.right, a.left - b.right, 0);
    var dy = Math.max(b.top - a.bottom, a.top - b.bottom, 0);
    return Math.sqrt(dx * dx + dy * dy);
  }
  function box(x, y, s) { return { left: x, top: y, right: x + s, bottom: y + s }; }
  function minGap(r, list) {
    var m = 9999;
    for (var i = 0; i < list.length; i++) { var g = gap(r, list[i]); if (g < m) m = g; }
    return m;
  }
  function overlapArea(a, b) {
    var x = Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left));
    var y = Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
    return x * y;
  }

  var assist, assistPos = { x: -1, y: -1 };
  function guardAssistant() {
    if (!assist) return;
    var S = CFG.ASSIST_SIZE, M = 8, vw = w.innerWidth, vh = w.innerHeight;
    var rects = nbRects();
    if (assistPos.x >= 0 && !assist.classList.contains('is-tucked') && minGap(box(assistPos.x, assistPos.y, S), rects) >= CFG.DODGE_PX) return;
    var best = null, bestScore = -1e9, step = 24;
    var px = assistPos.x >= 0 ? assistPos.x : vw - S - M;
    var py = assistPos.y >= 0 ? assistPos.y : vh - S - 88;
    for (var x = M; x <= vw - S - M; x += step) {
      for (var y = 32; y <= vh - S - M; y += step) {
        var g = minGap(box(x, y, S), rects);
        var near = Math.abs(x - px) + Math.abs(y - py);
        var edge = (vw - S - x) * 0.25 + (vh - S - y) * 0.1;
        var score = g >= CFG.DODGE_PX ? 5000 - near - edge : g;
        if (score > bestScore) { bestScore = score; best = { x: x, y: y, g: g }; }
      }
    }
    if (!best) return;
    var tucked = false;
    if (best.g < CFG.DODGE_PX) {
      // no clean spot: tuck against the right edge where it is least intrusive
      var bx = vw - S - 4, by = best.y, bg = -1;
      for (var yy = 32; yy <= vh - S - M; yy += step) {
        var gg = minGap(box(bx + 26, yy, S), rects);
        if (gg > bg) { bg = gg; by = yy; }
      }
      best = { x: bx, y: by };
      tucked = true;
    }
    assistPos = best;
    assist.style.left = best.x + 'px';
    assist.style.top = best.y + 'px';
    assist.classList.toggle('is-tucked', tucked);
  }

  var guardQueued = false, guardLast = 0;
  function queueGuard() {
    if (guardQueued) return;
    guardQueued = true;
    w.requestAnimationFrame(function () {
      guardQueued = false;
      var now = Date.now();
      if (now - guardLast < 120) { setTimeout(queueGuard, 130); return; }
      guardLast = now;
      guardAssistant();
    });
  }
  G.guard = queueGuard;

  function buildAssistant() {
    assist = d.createElement('button');
    assist.className = 'mb-assist';
    assist.type = 'button';
    assist.setAttribute('aria-label', 'ผู้ช่วย');
    assist.textContent = '?';
    assist.style.left = (w.innerWidth - 56) + 'px';
    assist.style.top = (w.innerHeight - 136) + 'px';
    assistPos = { x: w.innerWidth - 56, y: w.innerHeight - 136 };
    assist.addEventListener('click', function () {
      G.haptic('hold');
      var hint = G.hintProvider ? G.hintProvider() : '';
      var cue = G.cueSummary();
      G.toast(cue ? (hint + ' (' + cue + ')') : hint);
    });
    d.body.appendChild(assist);
  }

  /* ----------------------------------------------------------------- toast */
  var toastEl, toastTimer;
  G.toast = function (text, ms) {
    if (!text) return;
    if (!toastEl) {
      toastEl = d.createElement('div');
      toastEl.className = 'mb-toast';
      toastEl.setAttribute('role', 'status');
      d.body.appendChild(toastEl);
    }
    toastEl.textContent = String(text).split(/[\n]/)[0];
    toastEl.classList.remove('is-bottom');
    var rects = nbRects();
    var r = toastEl.getBoundingClientRect();
    var topOverlap = 0;
    var top = box(r.left, 28, 1); top.right = r.right; top.bottom = 28 + r.height;
    rects.forEach(function (x) { topOverlap += overlapArea(top, x); });
    if (topOverlap > 0) {
      var bot = { left: r.left, right: r.right, top: w.innerHeight - 24 - r.height, bottom: w.innerHeight - 24 };
      var botOverlap = 0;
      rects.forEach(function (x) { botOverlap += overlapArea(bot, x); });
      if (botOverlap < topOverlap) toastEl.classList.add('is-bottom');
    }
    void toastEl.offsetWidth;
    toastEl.classList.add('is-on');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toastEl.classList.remove('is-on'); }, ms || CFG.TOAST_MS);
  };

  /* ---------------------------------------------------- Sequential Beacon */
  var beaconEl = null;
  G.beacon = function (id) {
    var next = id ? d.getElementById(id) : null;
    if (next === beaconEl) return;
    if (beaconEl) beaconEl.classList.remove('mb-beacon');
    beaconEl = next;
    if (beaconEl && !beaconEl.disabled) beaconEl.classList.add('mb-beacon');
  };

  /* --------------------------------------------- Tactile progress (haptic) */
  var SPEEDS = ['1.8s', '1.3s', '0.9s', '0.55s', '0.35s'];
  var lastPct = 0, lastStage = '', level = 0;
  G.progress = function (pct, stage) {
    var bar = d.getElementById('mb-bar');
    var wrap = d.getElementById('mb-barwrap');
    var marks = d.querySelectorAll('#mb-marks span');
    if (stage !== lastStage || pct < lastPct) { lastPct = 0; level = 0; lastStage = stage; marks.forEach(function (m) { m.classList.remove('on'); }); }
    if (bar) bar.style.width = Math.max(0, Math.min(100, pct)) + '%';
    [25, 50, 75, 100].forEach(function (t, i) {
      if (lastPct < t && pct >= t) {
        level = i + 1;
        if (marks[i]) marks[i].classList.add('on');
        if (wrap) {
          wrap.style.setProperty('--mb-pulse-speed', SPEEDS[level]);
          wrap.classList.remove('is-cross');
          void wrap.offsetWidth;
          wrap.classList.add('is-cross');
        }
        G.haptic('tick' + t);
        G.emit('milestone', { pct: t, stage: stage });
      }
    });
    lastPct = pct;
  };
  G.resetProgress = function () { lastPct = 0; level = 0; lastStage = ''; };

  /* ---------------------------------------------- K-Line Heartbeat (signature)
     Each spike = one REAL answer from the ECU (timestamps come from the ESP).
     Silent ECU  -> perfectly flat line.
     Fast ECU    -> tall, evenly spaced beats.  Slow ECU -> short violet beats. */
  function Heartbeat(canvas, host) {
    var ctx = canvas.getContext('2d');
    var W = 0, H = 0, WINDOW = 3200, SILENT_MS = 1500;
    var shapes = [], offset = null, lastBeat = 0, lastShape = -1e9, rttAvg = 0;
    function resize() {
      var dpr = Math.min(w.devicePixelRatio || 1, 2);
      var r = canvas.getBoundingClientRect();
      W = r.width; H = r.height;
      canvas.width = Math.max(1, W * dpr); canvas.height = Math.max(1, H * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    function kernel(dt) {
      if (dt < 0 || dt > 170) return 0;
      if (dt < 50) return Math.sin(dt / 50 * Math.PI);
      return -0.3 * Math.sin((dt - 50) / 120 * Math.PI);
    }
    this.feed = function (espNow, list) {
      var recv = performance.now();
      var o = recv - espNow;
      offset = offset == null ? o : (o < offset ? o : offset * 0.95 + o * 0.05);
      list.forEach(function (b) {
        var t = b[0] + offset;
        lastBeat = Math.max(lastBeat, t);
        rttAvg = rttAvg ? rttAvg * 0.8 + b[1] * 0.2 : b[1];
        if (t - lastShape >= 200) { shapes.push({ t: t, rtt: b[1] }); lastShape = t; }
      });
    };
    this.reset = function () { shapes = []; lastBeat = 0; };
    function frame() {
      var now = performance.now();
      var silent = !lastBeat || now - lastBeat > SILENT_MS;
      if (silent && shapes.length) shapes = [];
      while (shapes.length && now - shapes[0].t > WINDOW + 400) shapes.shift();
      var health = silent ? 'silent' : (rttAvg > 150 ? 'slow' : 'alive');
      if (host.dataset.health !== health) host.dataset.health = health;
      ctx.clearRect(0, 0, W, H);
      var mid = H * 0.62;
      var grad = ctx.createLinearGradient(0, 0, W, 0);
      var col = silent ? '142,155,174' : (rttAvg > 150 ? '139,92,255' : '0,229,255');
      grad.addColorStop(0, 'rgba(' + col + ',0)');
      grad.addColorStop(0.35, 'rgba(' + col + ',.75)');
      grad.addColorStop(1, 'rgba(' + col + ',1)');
      ctx.lineWidth = 2; ctx.lineJoin = 'round'; ctx.strokeStyle = grad;
      if (!silent) { ctx.shadowColor = 'rgba(' + col + ',.7)'; ctx.shadowBlur = 6; } else ctx.shadowBlur = 0;
      ctx.beginPath();
      for (var x = 0; x <= W; x += 1.5) {
        var tt = now - (W - x) / W * WINDOW;
        var y = mid;
        for (var i = 0; i < shapes.length; i++) {
          var s = shapes[i];
          var dt = tt - s.t;
          if (dt < 0 || dt > 170) continue;
          var amp = H * 0.5 * Math.max(0.3, Math.min(1, 1.15 - s.rtt / 200));
          y -= amp * kernel(dt);
        }
        if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.stroke();
      w.requestAnimationFrame(frame);
    }
    resize();
    w.addEventListener('resize', resize);
    w.requestAnimationFrame(frame);
  }
  G.heartbeat = null;
  G.attachHeartbeat = function (canvas, host) { G.heartbeat = new Heartbeat(canvas, host || canvas.parentNode); return G.heartbeat; };

  /* -------------------------------------------------------- native events */
  G.nativeEvent = function (type, payload) {
    var p = payload;
    if (typeof payload === 'string') { try { p = JSON.parse(payload); } catch (e) { p = payload; } }
    G.emit('native:' + type, p);
  };

  /* ------------------------------------------------------------------ boot */
  G.init = function () {
    if (G.ready) return G.root;
    G.ready = true;
    G.root = oneFace();
    buildCues();
    buildAssistant();
    tickClock();
    setInterval(tickClock, 30000);
    phoneBatteryFallback();
    var mo = new MutationObserver(function () {
      if (d.querySelectorAll('#motorboy').length > 1) oneFace();
      queueGuard();
    });
    mo.observe(d.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['disabled', 'class', 'hidden', 'open'] });
    w.addEventListener('scroll', queueGuard, { passive: true });
    w.addEventListener('resize', queueGuard);
    d.addEventListener('toggle', queueGuard, true);
    setInterval(queueGuard, 900);
    queueGuard();
    return G.root;
  };
})(window, document);
''',
    'ESP8266_Firmware/data/app.js': r'''/* MotorBoy ECU Garage - application logic (talks to the ESP8266 API) */
(function (w, d) {
  'use strict';
  var G = w.MOTORBOY.PROJECT.GARAGE;
  G.init();

  var $ = function (id) { return d.getElementById(id); };
  var SIZES = [32, 48, 64, 96, 128, 192, 256, 384];
  var S = {
    connected: false, fileSize: 0, fileOk: false, sumOk: false, firstStatus: true,
    job: { state: 'idle', kind: 'none', pct: 0, stage: '', msg: '' }, prevJob: null,
    files: { upload: 0, dump: 0, backup: 0 }, carV: null, linkFails: 0, seq: 0,
    showJobUntil: 0, native: G.isNative(), busyBtn: {}
  };

  /* ------------------------------------------------------------------ api */
  function lock() { $('lock').hidden = false; $('app').hidden = true; G.setLink('lost'); }
  function api(path, opts) {
    opts = opts || {};
    opts.headers = Object.assign({ 'X-MotorBoy-App': G.token() }, opts.headers || {});
    return fetch(path, opts).then(function (r) {
      if (r.status === 403) { lock(); throw new Error('forbidden'); }
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok) { var e = new Error(j.error || ('HTTP ' + r.status)); e.data = j; throw e; }
        return j;
      });
    });
  }
  function post(path, body) { return api(path, { method: 'POST', body: body }); }
  function fail(e) { G.haptic('warn'); G.toast(e && e.message ? e.message : 'เกิดข้อผิดพลาด'); }
  function withBusy(btn, fn) {
    if (btn.dataset.busy) return;
    btn.dataset.busy = '1'; btn.disabled = true;
    Promise.resolve().then(fn).catch(fail).then(function () { delete btn.dataset.busy; refresh(); });
  }

  /* ------------------------------------------------------------ hold button */
  function hold(btn, ms, fn) {
    var t0 = 0, raf = 0, on = false;
    function stop() { on = false; cancelAnimationFrame(raf); btn.style.setProperty('--hold', 0); }
    function loop() {
      if (!on) return;
      var p = Math.min(1, (performance.now() - t0) / ms);
      btn.style.setProperty('--hold', p);
      if (p >= 1) { on = false; G.haptic('ok'); fn(); setTimeout(function () { btn.style.setProperty('--hold', 0); }, 200); return; }
      raf = requestAnimationFrame(loop);
    }
    function start() { if (btn.disabled || on) return; on = true; t0 = performance.now(); G.haptic('hold'); loop(); }
    function cancel() { if (on) { stop(); G.toast('กดค้างต่อเนื่องเพื่อยืนยัน'); } }
    btn.addEventListener('pointerdown', start);
    ['pointerup', 'pointerleave', 'pointercancel'].forEach(function (e) { btn.addEventListener(e, cancel); });
    btn.addEventListener('keydown', function (e) { if ((e.key === 'Enter' || e.key === ' ') && !e.repeat) { e.preventDefault(); start(); } });
    btn.addEventListener('keyup', cancel);
    btn.addEventListener('contextmenu', function (e) { e.preventDefault(); });
  }

  /* ----------------------------------------------------------- rendering */
  function setTile(id, v, digits, stale) {
    var t = $(id);
    t.classList.toggle('is-stale', stale || v == null);
    t.querySelector('.v').textContent = v == null ? '—' : Number(v).toFixed(digits);
  }
  function critical() { return S.carV != null && S.carV <= G.config.CAR_CRIT_V; }
  function running() { return S.job.state === 'running'; }

  function refresh() {
    var run = running() || S.otaRunning;
    $('btn-connect').disabled = run || !!$('btn-connect').dataset.busy;
    $('btn-dump').disabled = run || !S.connected || !!$('btn-dump').dataset.busy;
    $('btn-pick').disabled = run;
    $('btn-checksum').disabled = run || !S.fileOk || !!$('btn-checksum').dataset.busy;
    $('btn-flash').disabled = run || !(S.connected && S.fileOk && S.sumOk) || critical();
    $('btn-recovery').disabled = run || !(S.connected && S.files.backup > 0) || critical();
    $('btn-save-dump').disabled = !(S.files.dump > 0);
    $('btn-save-backup').disabled = !(S.files.backup > 0);
    $('btn-save-upload').disabled = !(S.files.upload > 0);
    $('btn-dtc').disabled = run || !S.connected;
    $('btn-dtc-clear').disabled = run || !S.connected;
    $('btn-connect').textContent = S.connected ? 'เชื่อมต่อแล้ว ✓' : 'เชื่อมต่อกล่อง';
    $('flash-note').textContent = critical() ? 'แบตรถวิกฤต — ห้ามแฟลช' : (S.sumOk ? 'Checksum ผ่านแล้ว พร้อมแฟลช' : '');
    $('rec-note').textContent = S.files.backup > 0
      ? 'พบ /backup_orig.bin (' + Math.round(S.files.backup / 1024) + ' KB) — Recovery เขียนกลับด้วยบล็อก 64 ไบต์ (Safe-Speed)'
      : 'ยังไม่มีไฟล์สำรอง — ดูดไฟล์จากกล่องก่อนแฟลชครั้งแรก';

    var steps = { s1: S.connected, s2: S.files.dump > 0 || S.files.backup > 0, s3: S.fileOk, s4: S.sumOk, s5: false };
    var now = !S.connected ? 's1' : (!S.fileOk ? 's3' : (!S.sumOk ? 's4' : 's5'));
    Object.keys(steps).forEach(function (k) {
      $(k).classList.toggle('is-done', !!steps[k]);
      $(k).classList.toggle('is-now', k === now);
    });

    var b = null;
    if (!run) {
      if (!S.connected) b = 'btn-connect';
      else if (!S.fileOk) b = 'btn-pick';
      else if (!S.sumOk) b = 'btn-checksum';
      else if (!critical()) b = 'btn-flash';
    }
    G.beacon(b);
    G.guard();
  }

  G.hintProvider = function () {
    if (running()) return 'กำลังทำงาน ห้ามถอดไฟหรือปิดแอป';
    if (!S.connected) return 'เริ่มจากกด "เชื่อมต่อกล่อง"';
    if (critical()) return 'แบตรถต่ำเกินไป ชาร์จก่อนแล้วค่อยแฟลช';
    if (!S.files.backup) return 'แนะนำให้ดูดไฟล์เดิมเก็บไว้ก่อนแฟลช';
    if (!S.fileOk) return 'เลือกไฟล์ .BIN ที่จะแฟลช';
    if (!S.sumOk) return 'กด "ตรวจเช็ก/ซ่อม Checksum" ก่อน';
    return 'พร้อมแล้ว กดค้างที่ "แฟลชลงกล่อง"';
  };

  function renderJob(on, pct, stage, msg) {
    $('job').classList.toggle('is-on', on);
    if (!on) return;
    G.progress(pct, stage);
    $('job-pct').textContent = pct + '%';
    $('job-msg').textContent = msg || '';
    $('btn-abort').disabled = !running();
  }

  /* ------------------------------------------------------------- polling */
  var statusBusy = false, liveBusy = false;
  function pollStatus() {
    if (statusBusy) return;
    statusBusy = true;
    api('/api/status').then(function (s) {
      S.linkFails = 0;
      S.connected = !!s.link.ecu;
      S.files = s.files;
      $('ecu-id').textContent = s.link.id ? 'ECU ' + s.link.id : '—';
      G.setLink(s.link.ecu && s.link.age < 2500 ? 'ok' : 'seek');

      var j = s.job, prev = S.prevJob;
      S.job = j;
      if (S.firstStatus) {
        S.firstStatus = false;
        if (s.files.upload && SIZES.indexOf(s.files.upload / 1024) >= 0) { S.fileSize = s.files.upload; S.fileOk = true; noteFile(); quietCheck(); }
      }
      if (prev && prev.state === 'running' && j.state !== 'running') onJobEnd(j);
      S.prevJob = j;
      var showing = running() || Date.now() < S.showJobUntil;
      if (!S.otaRunning) renderJob(showing, j.pct, j.stage || j.kind, j.msg);
      refresh();
    }).catch(function (e) {
      if (e.message === 'forbidden') return;
      if (++S.linkFails >= 3) G.setLink('lost');
    }).then(function () { statusBusy = false; });
  }

  function pollLive() {
    if (liveBusy || $('app').hidden) return;
    liveBusy = true;
    api('/api/live?since=' + S.seq).then(function (l) {
      S.seq = l.seq;
      if (G.heartbeat && l.beats && l.beats.length) G.heartbeat.feed(l.now, l.beats);
      var stale = !l.ecu || l.age > 2500;
      $('rpm').textContent = l.rpm != null && !stale ? Math.round(l.rpm) : '—';
      setTile('t-tps', l.tps, 1, stale); setTile('t-bat', l.bat, 1, stale); setTile('t-ect', l.ect, 0, stale);
      setTile('t-o2', l.o2, 2, stale); setTile('t-ign', l.ign, 1, stale); setTile('t-inj', l.inj, 2, stale);
      S.carV = (l.bat != null && !stale) ? l.bat : null;
      G.setCarVoltage(S.carV);
      var txt = stale ? 'กล่องเงียบ' : (l.rtt > 150 ? 'ตอบช้า ' + l.rtt + ' ms' : 'ตอบไว ' + l.rtt + ' ms');
      $('pulse-text').textContent = txt;
    }).catch(function () { /* status poll handles link cue */ }).then(function () { liveBusy = false; });
  }

  function onJobEnd(j) {
    S.showJobUntil = Date.now() + 8000;
    if (j.state === 'done') {
      G.haptic('tick100');
      G.toast(j.msg || 'เสร็จสิ้น');
      if (j.kind === 'dump') post('/api/livemode?on=1').catch(function () {});
      else setTimeout(function () { post('/api/connect').catch(function () {}); }, 4500);
    } else {
      G.haptic('fail');
      G.toast(j.msg || (j.state === 'aborted' ? 'ยกเลิกแล้ว' : 'ล้มเหลว'));
      if (j.kind === 'dump') post('/api/livemode?on=1').catch(function () {});
    }
  }

  /* ------------------------------------------------------------- actions */
  $('btn-connect').onclick = function () {
    withBusy(this, function () {
      G.setLink('seek');
      return post('/api/connect').then(function () { G.haptic('ok'); G.toast('เชื่อมต่อ ECU แล้ว'); });
    });
  };

  $('btn-dump').onclick = function () {
    withBusy(this, function () {
      return post('/api/dump/start').then(function () { S.showJobUntil = Date.now() + 8000; G.resetProgress(); G.toast('เริ่มดูดไฟล์ Flash'); });
    });
  };

  $('btn-pick').onclick = function () { $('file-input').click(); };
  $('file-input').onchange = function () {
    var f = this.files && this.files[0];
    this.value = '';
    if (!f) return;
    var kb = f.size / 1024;
    if (SIZES.indexOf(kb) < 0) { G.haptic('warn'); G.toast('ขนาด ' + Math.round(kb) + ' KB ไม่รองรับ (32–384 KB)'); return; }
    var fd = new FormData();
    fd.append('file', f, 'upload.bin');
    $('file-note').textContent = 'กำลังอัปโหลด ' + f.name + ' …';
    api('/api/upload', { method: 'POST', body: fd }).then(function (r) {
      S.fileSize = r.size; S.fileOk = true; S.sumOk = false;
      $('sum-note').textContent = '';
      $('file-note').textContent = f.name + ' · ' + r.sizeKB + ' KB (Auto-Detect)';
      G.haptic('ok'); G.toast('รับไฟล์ ' + r.sizeKB + ' KB แล้ว ตรวจ Checksum ต่อได้เลย');
      refresh();
    }).catch(function (e) { S.fileOk = false; S.sumOk = false; $('file-note').textContent = 'อัปโหลดไม่สำเร็จ'; fail(e); refresh(); });
  };
  function noteFile() { $('file-note').textContent = 'ไฟล์ในกล่อง ' + Math.round(S.fileSize / 1024) + ' KB'; }

  function sumText(r) {
    var a = r.algo === 'none' ? '' : ' (' + r.algo + ')';
    return r.valid ? (r.fixed ? 'ซ่อม Checksum' + a + ' แล้ว ผ่านการตรวจ' : 'Checksum' + a + ' ผ่านอยู่แล้ว') : 'Checksum ยังไม่ผ่าน';
  }
  function quietCheck() {
    post('/api/checksum?mode=check').then(function (r) { S.sumOk = !!r.valid; $('sum-note').textContent = sumText(r); refresh(); }).catch(function () {});
  }
  $('btn-checksum').onclick = function () {
    withBusy(this, function () {
      return post('/api/checksum?mode=fix&algo=auto').then(function (r) {
        S.sumOk = !!r.valid;
        $('sum-note').textContent = sumText(r);
        G.haptic(r.valid ? 'ok' : 'warn');
        G.toast(sumText(r));
      });
    });
  };

  hold($('btn-flash'), 900, function () {
    post('/api/flash/start').then(function () { S.showJobUntil = Date.now() + 8000; G.resetProgress(); G.toast('เริ่มแฟลช ห้ามถอดไฟ'); pollStatus(); }).catch(fail);
  });
  hold($('btn-recovery'), 1200, function () {
    post('/api/flash/start?recovery=1').then(function () { S.showJobUntil = Date.now() + 8000; G.resetProgress(); G.toast('เริ่มกู้ชีพกล่อง (Safe-Speed)'); pollStatus(); }).catch(fail);
  });
  $('btn-abort').onclick = function () { post('/api/abort').then(function () { G.toast('ส่งคำสั่งยกเลิกแล้ว'); }).catch(fail); };

  function saveFile(which) {
    var path = '/api/download?f=' + which, name = 'motorboy_' + which + '.bin';
    var n = w.MotorBoyNative;
    if (n && n.download) { n.download(path, name); G.toast('กำลังบันทึก ' + name); return; }
    fetch(path, { headers: { 'X-MotorBoy-App': G.token() } }).then(function (r) { return r.blob(); }).then(function (b) {
      var a = d.createElement('a'); a.href = URL.createObjectURL(b); a.download = name; d.body.appendChild(a); a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
    }).catch(fail);
  }
  $('btn-save-dump').onclick = function () { saveFile('dump'); };
  $('btn-save-backup').onclick = function () { saveFile('backup'); };
  $('btn-save-upload').onclick = function () { saveFile('upload'); };

  $('btn-dtc').onclick = function () {
    withBusy(this, function () {
      return api('/api/dtc').then(function (r) {
        var ul = $('dtc-list'); ul.innerHTML = '';
        if (!r.codes.length) { G.toast('ไม่พบรหัสข้อผิดพลาด'); return; }
        r.codes.forEach(function (c) {
          var li = d.createElement('li');
          li.innerHTML = '<span class="mb-mono">DTC ' + c.code + '</span><span class="' + (c.active ? 'on' : '') + '">' + (c.active ? 'ปัจจุบัน' : 'ประวัติ') + '</span>';
          ul.appendChild(li);
        });
        G.toast('พบ ' + r.codes.length + ' รหัส');
      });
    });
  };
  $('btn-dtc-clear').onclick = function () {
    withBusy(this, function () {
      return post('/api/dtc/clear').then(function () { $('dtc-list').innerHTML = ''; G.haptic('ok'); G.toast('ลบ DTC แล้ว'); });
    });
  };

  /* ----------------------------------------------------- Dual-OTA (native) */
  function otaInfo() {
    try { return JSON.parse(w.MotorBoyNative.otaInfo()); } catch (e) { return null; }
  }
  function otaRender(i) {
    if (!i) return;
    var parts = [];
    if (!i.enabled) parts.push('ยังไม่ได้ตั้งค่า URL อัปเดต (MB_OTA_URL)');
    else if (i.version) parts.push('เวอร์ชันที่โหลดไว้: ' + i.version);
    if (i.fwReady) parts.push('Firmware พร้อม');
    if (i.fsReady) parts.push('UI พร้อม');
    $('ota-note').textContent = parts.join(' · ') || 'ยังไม่มีไฟล์อัปเดต';
    $('btn-ota-check').disabled = !i.enabled || S.otaRunning;
    $('btn-ota-push').disabled = !(i.fwReady || i.fsReady) || S.otaRunning || running();
  }
  if (S.native) {
    $('ota-card').hidden = false;
    otaRender(otaInfo());
    $('btn-ota-check').onclick = function () { S.otaRunning = true; G.resetProgress(); w.MotorBoyNative.otaCheck(); otaRender(otaInfo()); };
    $('btn-ota-push').onclick = function () { S.otaRunning = true; G.resetProgress(); w.MotorBoyNative.otaPush(); otaRender(otaInfo()); };
    G.on('native:ota', function (e) {
      if (!e) return;
      if (e.phase === 'error' || e.phase === 'done') {
        S.otaRunning = false; S.showJobUntil = Date.now() + 6000;
        renderJob(true, e.phase === 'done' ? 100 : (e.pct || 0), 'ota-end', e.msg);
        G.haptic(e.phase === 'done' ? 'tick100' : 'fail'); G.toast(e.msg);
      } else {
        S.otaRunning = true; renderJob(true, e.pct || 0, 'ota-' + e.phase, e.msg);
      }
      otaRender(otaInfo()); refresh();
    });
  }

  /* ---------------------------------------------------------------- boot */
  G.attachHeartbeat($('pulse-canvas'), $('pulse'));
  G.setLink('idle');
  refresh();
  pollStatus();
  setInterval(pollStatus, 500);
  setInterval(pollLive, 260);
})(window, document);
''',
    'ESP8266_Firmware/data/central.css': r'''/* ==========================================================================
   MotorBoy Central V4.1 Balanced  --  L1 CORE
   Tokens, type scale, 8px grid, motion. Projects may NOT override these.
   ========================================================================== */
:root {
  /* colour tokens */
  --mb-bg: #0A0A12;
  --mb-brand-red: #FF0033;          /* brand tag ONLY */
  --mb-violet: #8B5CFF;
  --mb-cyan: #00E5FF;
  --mb-text: #ECEAF4;
  --mb-surface: #12121E;
  --mb-surface-2: #191929;
  --mb-line: rgba(236, 234, 244, .10);
  --mb-dim: rgba(236, 234, 244, .56);
  --mb-warn: #FFA21F;
  --mb-danger: #FF5468;

  /* type scale */
  --mb-fs-display: 40px;
  --mb-fs-h1: 30px;
  --mb-fs-body: 16px;
  --mb-fs-small: 13px;
  --mb-font: "Noto Sans Thai", "Sarabun", system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  --mb-mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace;

  /* 8px grid */
  --mb-u: 8px;
  --mb-1: 8px;
  --mb-2: 16px;
  --mb-3: 24px;
  --mb-4: 32px;
  --mb-5: 40px;
  --mb-6: 48px;
  --mb-radius: 16px;

  /* motion: Smooth 120% */
  --mb-ease: cubic-bezier(.34, 1.4, .4, 1);
  --mb-dur: 280ms;
  --mb-motion: var(--mb-dur) var(--mb-ease);
}

*, *::before, *::after { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body {
  margin: 0;
  background: var(--mb-bg);
  color: var(--mb-text);
  font: 400 var(--mb-fs-body)/1.5 var(--mb-font);
  -webkit-tap-highlight-color: transparent;
  overscroll-behavior-y: none;
}

.mb-display { font-size: var(--mb-fs-display); line-height: 1.1; font-weight: 700; letter-spacing: -.01em; margin: 0; }
.mb-h1 { font-size: var(--mb-fs-h1); line-height: 1.2; font-weight: 700; margin: 0 0 var(--mb-2); }
.mb-body { font-size: var(--mb-fs-body); }
.mb-small { font-size: var(--mb-fs-small); color: var(--mb-dim); }
.mb-mono { font-family: var(--mb-mono); font-variant-numeric: tabular-nums; }

.mb-brand-tag {
  display: inline-flex; align-items: center; gap: var(--mb-1);
  font-weight: 800; font-size: var(--mb-fs-small); letter-spacing: .14em;
  color: #fff; background: var(--mb-brand-red);
  padding: 4px var(--mb-1); border-radius: 6px;
}

.mb-card {
  background: var(--mb-surface);
  border: 1px solid var(--mb-line);
  border-radius: var(--mb-radius);
  padding: var(--mb-3) var(--mb-2);
  margin: 0 0 var(--mb-2);
}

.mb-btn {
  appearance: none; border: 1px solid var(--mb-line);
  min-height: var(--mb-6); padding: 0 var(--mb-3);
  border-radius: 12px; cursor: pointer;
  background: var(--mb-surface-2); color: var(--mb-text);
  font: 600 var(--mb-fs-body)/1 var(--mb-font);
  transition: transform var(--mb-motion), background var(--mb-motion), border-color var(--mb-motion), opacity var(--mb-motion), box-shadow var(--mb-motion);
  position: relative; user-select: none; -webkit-user-select: none; touch-action: manipulation;
}
.mb-btn:active:not(:disabled) { transform: scale(.96); }
.mb-btn:disabled { opacity: .38; cursor: not-allowed; }
.mb-btn--primary { background: var(--mb-violet); border-color: transparent; color: #fff; }
.mb-btn--cyan { background: transparent; border-color: var(--mb-cyan); color: var(--mb-cyan); }
.mb-btn--ghost { background: transparent; }
.mb-btn:focus-visible { outline: 2px solid var(--mb-cyan); outline-offset: 2px; }

.mb-progress { height: var(--mb-1); border-radius: 999px; background: var(--mb-surface-2); overflow: hidden; position: relative; }
.mb-progress > i { display: block; height: 100%; width: 0; background: linear-gradient(90deg, var(--mb-violet), var(--mb-cyan)); border-radius: inherit; transition: width var(--mb-motion); }

@media (prefers-reduced-motion: reduce) {
  :root { --mb-dur: 1ms; }
}
''',
    'ESP8266_Firmware/data/index.html': r'''<!doctype html>
<html lang="th">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0A0A12">
<title>MotorBoy ECU Garage</title>
<link rel="stylesheet" href="central.css">
<link rel="stylesheet" href="skin-garage.css">
</head>
<body>
<div id="motorboy">

  <header class="mb-head">
    <div>
      <span class="mb-brand-tag">MOTORBOY</span>
      <div class="mb-sub" style="margin-top:8px">ECU Garage · V4.1</div>
    </div>
    <div class="mb-small mb-mono" id="ecu-id">—</div>
  </header>

  <section id="lock" class="mb-card mb-lock" hidden>
    <h2 class="mb-h1">เปิดผ่านแอป MotorBoy เท่านั้น</h2>
    <p>หน้านี้ถูกล็อกสำหรับแอปช่างโดยเฉพาะ</p>
  </section>

  <main id="app">
    <section class="mb-card">
      <div class="mb-hero"><h1 class="mb-display mb-mono" id="rpm">—</h1><span class="mb-unit">rpm</span></div>
      <div class="mb-pulse" id="pulse" data-health="silent">
        <canvas id="pulse-canvas" aria-label="K-Line heartbeat"></canvas>
        <div class="mb-pulse-meta"><span>K-Line</span><b id="pulse-text">กล่องเงียบ</b></div>
      </div>
    </section>

    <section class="mb-card">
      <div class="mb-grid">
        <div class="mb-tile is-stale" id="t-tps"><div class="k">TPS</div><div><span class="v">—</span><span class="u">%</span></div></div>
        <div class="mb-tile is-stale" id="t-bat"><div class="k">BAT</div><div><span class="v">—</span><span class="u">V</span></div></div>
        <div class="mb-tile is-stale" id="t-ect"><div class="k">ECT</div><div><span class="v">—</span><span class="u">°C</span></div></div>
        <div class="mb-tile is-stale" id="t-o2"><div class="k">O2</div><div><span class="v">—</span><span class="u">V</span></div></div>
        <div class="mb-tile is-stale" id="t-ign"><div class="k">IGN</div><div><span class="v">—</span><span class="u">°</span></div></div>
        <div class="mb-tile is-stale" id="t-inj"><div class="k">INJ</div><div><span class="v">—</span><span class="u">ms</span></div></div>
      </div>
    </section>

    <section class="mb-card">
      <h2 class="mb-h1">งานแฟลช</h2>
      <div class="mb-steps">
        <div class="mb-step" id="s1"><div class="n">1</div><div>
          <h3>เชื่อมต่อ ECU</h3>
          <div class="mb-row"><button class="mb-btn mb-btn--primary" id="btn-connect" data-never-block>เชื่อมต่อกล่อง</button></div>
        </div></div>

        <div class="mb-step" id="s2"><div class="n">2</div><div>
          <h3>ดูดไฟล์ Flash (สำรอง)</h3>
          <div class="mb-row">
            <button class="mb-btn" id="btn-dump" data-never-block>ดูดไฟล์ .BIN</button>
            <button class="mb-btn mb-btn--ghost" id="btn-save-dump" data-never-block disabled>บันทึกไฟล์</button>
          </div>
        </div></div>

        <div class="mb-step" id="s3"><div class="n">3</div><div>
          <h3>เลือกไฟล์ที่จะแฟลช</h3>
          <div class="mb-row"><button class="mb-btn" id="btn-pick" data-never-block>เลือกไฟล์ .BIN</button></div>
          <input type="file" id="file-input" accept=".bin,.BIN,application/octet-stream" hidden>
          <div class="mb-note" id="file-note">ยังไม่ได้เลือกไฟล์ (รองรับ 32–384 KB)</div>
        </div></div>

        <div class="mb-step" id="s4"><div class="n">4</div><div>
          <h3>ตรวจเช็ก / ซ่อม Checksum</h3>
          <div class="mb-row"><button class="mb-btn mb-btn--cyan" id="btn-checksum" data-never-block disabled>ตรวจเช็ก/ซ่อม Checksum</button></div>
          <div class="mb-note" id="sum-note"></div>
        </div></div>

        <div class="mb-step" id="s5"><div class="n">5</div><div>
          <h3>แฟลชลงกล่อง</h3>
          <div class="mb-row"><button class="mb-btn mb-btn--primary mb-hold" id="btn-flash" data-never-block disabled>กดค้างเพื่อแฟลชลงกล่อง</button></div>
          <div class="mb-note" id="flash-note"></div>
        </div></div>
      </div>

      <div class="mb-job" id="job">
        <div class="mb-progress" id="mb-barwrap"><i id="mb-bar"></i><span class="ticks"><s></s><s></s><s></s></span></div>
        <div class="meta"><span id="job-msg">—</span><b class="mb-mono" id="job-pct">0%</b></div>
        <div class="marks" id="mb-marks"><span></span><span></span><span></span><span></span></div>
        <div class="mb-row"><button class="mb-btn mb-btn--ghost" id="btn-abort" data-never-block>ยกเลิก</button></div>
      </div>

      <details class="mb-fold" style="margin-top:16px">
        <summary>โหมดกู้ชีพกล่อง &amp; ไฟล์สำรอง</summary>
        <div class="mb-note" id="rec-note">Recovery เขียน /backup_orig.bin กลับด้วยบล็อก 64 ไบต์ (Safe-Speed)</div>
        <div class="mb-row">
          <button class="mb-btn mb-hold" id="btn-recovery" data-never-block disabled>กดค้างเพื่อกู้ชีพกล่อง</button>
          <button class="mb-btn mb-btn--ghost" id="btn-save-backup" data-never-block disabled>บันทึกไฟล์เดิม</button>
          <button class="mb-btn mb-btn--ghost" id="btn-save-upload" data-never-block disabled>บันทึกไฟล์ที่ซ่อมแล้ว</button>
        </div>
      </details>
    </section>

    <section class="mb-card">
      <h2 class="mb-h1">รหัสข้อผิดพลาด</h2>
      <div class="mb-row">
        <button class="mb-btn" id="btn-dtc" data-never-block>อ่าน DTC</button>
        <button class="mb-btn mb-btn--ghost" id="btn-dtc-clear" data-never-block>ลบ DTC</button>
      </div>
      <ul class="mb-dtc" id="dtc-list"></ul>
    </section>

    <section class="mb-card" id="ota-card" hidden>
      <h2 class="mb-h1">อัปเดต OTA</h2>
      <div class="mb-note" id="ota-note">ดาวน์โหลดไฟล์อัปเดตเมื่อมีเน็ต แล้วยิงลงกล่องแบบออฟไลน์</div>
      <div class="mb-row">
        <button class="mb-btn" id="btn-ota-check" data-never-block>ดาวน์โหลดอัปเดต (4G/5G)</button>
        <button class="mb-btn mb-btn--cyan" id="btn-ota-push" data-never-block disabled>ยิง OTA ลงกล่อง</button>
      </div>
    </section>
  </main>
</div>
<script src="adapter.js"></script>
<script src="app.js"></script>
</body>
</html>
''',
    'ESP8266_Firmware/data/skin-garage.css': r'''/* ==========================================================================
   MotorBoy GARAGE  --  L3 SKIN
   Workshop accents (max 2 colours) + project-specific components.
   ========================================================================== */
:root {
  --mb-project-accent-1: #FF8C00;   /* workshop orange */
  --mb-project-accent-2: #8E9BAE;   /* steel grey */
}

#motorboy { max-width: 560px; margin: 0 auto; padding: var(--mb-4) var(--mb-2) 120px; position: relative; }

/* ---------- peripheral cue strip (7px dots on the top edge) ---------- */
.mb-cues {
  position: fixed; top: 6px; right: var(--mb-2); z-index: 50;
  display: flex; align-items: center; gap: var(--mb-1);
  padding: 4px 8px; border-radius: 999px;
  background: rgba(10, 10, 18, .6); backdrop-filter: blur(6px);
  pointer-events: none;
}
.mb-cue {
  width: 7px; height: 7px; border-radius: 50%;
  background: var(--mb-project-accent-2); opacity: .35;
  transition: background var(--mb-motion), opacity var(--mb-motion), box-shadow var(--mb-motion);
}
.mb-cue[data-state="ok"]    { background: var(--mb-cyan); opacity: 1; box-shadow: 0 0 6px rgba(0, 229, 255, .7); }
.mb-cue[data-state="info"]  { background: var(--mb-violet); opacity: .9; }
.mb-cue[data-state="warn"]  { background: var(--mb-project-accent-1); opacity: 1; animation: mb-blink 1.8s ease-in-out infinite; }
.mb-cue[data-state="crit"]  { background: var(--mb-danger); opacity: 1; animation: mb-blink .8s ease-in-out infinite; }
.mb-cue[data-state="seek"]  { background: var(--mb-cyan); opacity: 1; animation: mb-blink 1.2s ease-in-out infinite; }
.mb-cue[data-state="night"] { background: var(--mb-project-accent-1); opacity: 1; animation: mb-blink 2.6s ease-in-out infinite; }
@keyframes mb-blink { 0%, 100% { opacity: 1; } 50% { opacity: .18; } }

/* ---------- header ---------- */
.mb-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: var(--mb-3); }
.mb-head .mb-sub { color: var(--mb-project-accent-2); font-size: var(--mb-fs-small); letter-spacing: .08em; text-transform: uppercase; }

/* ---------- hero rpm ---------- */
.mb-hero { display: flex; align-items: baseline; gap: var(--mb-1); margin-bottom: var(--mb-1); }
.mb-hero .mb-unit { color: var(--mb-project-accent-2); font-size: var(--mb-fs-body); }

/* ---------- K-Line heartbeat (AI signature) ---------- */
.mb-pulse { position: relative; padding: var(--mb-1) var(--mb-2); }
.mb-pulse canvas { width: 100%; height: 64px; display: block; }
.mb-pulse .mb-pulse-meta { display: flex; justify-content: space-between; font-size: var(--mb-fs-small); color: var(--mb-dim); }
.mb-pulse[data-health="silent"] .mb-pulse-meta b { color: var(--mb-project-accent-2); }
.mb-pulse[data-health="alive"] .mb-pulse-meta b { color: var(--mb-cyan); }
.mb-pulse[data-health="slow"] .mb-pulse-meta b { color: var(--mb-violet); }

/* ---------- live grid ---------- */
.mb-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: var(--mb-1); }
.mb-tile { background: var(--mb-surface-2); border-radius: 12px; padding: var(--mb-2); border: 1px solid transparent; transition: border-color var(--mb-motion); }
.mb-tile .k { font-size: var(--mb-fs-small); color: var(--mb-project-accent-2); letter-spacing: .08em; }
.mb-tile .v { font-size: 24px; font-weight: 700; font-family: var(--mb-mono); }
.mb-tile .u { font-size: var(--mb-fs-small); color: var(--mb-dim); margin-left: 4px; }
.mb-tile.is-stale .v { opacity: .35; }

/* ---------- steps ---------- */
.mb-steps { display: grid; gap: var(--mb-2); }
.mb-step { display: grid; grid-template-columns: var(--mb-4) 1fr; gap: var(--mb-2); align-items: start; }
.mb-step .n {
  width: var(--mb-4); height: var(--mb-4); border-radius: 50%;
  display: grid; place-items: center; font-weight: 700; font-size: var(--mb-fs-small);
  border: 1px solid var(--mb-line); color: var(--mb-project-accent-2);
  transition: all var(--mb-motion);
}
.mb-step.is-done .n { background: var(--mb-cyan); color: #04141a; border-color: transparent; }
.mb-step.is-now .n { border-color: var(--mb-project-accent-1); color: var(--mb-project-accent-1); }
.mb-step h3 { margin: 0 0 4px; font-size: var(--mb-fs-body); }
.mb-row { display: flex; flex-wrap: wrap; gap: var(--mb-1); margin-top: var(--mb-1); }
.mb-note { font-size: var(--mb-fs-small); color: var(--mb-dim); margin-top: var(--mb-1); min-height: 20px; }

/* ---------- Sequential Action Beacon ---------- */
.mb-beacon { border-color: var(--mb-project-accent-1) !important; }
.mb-beacon::after {
  content: ""; position: absolute; inset: -4px; border-radius: 16px; pointer-events: none;
  border: 2px solid var(--mb-project-accent-1);
  animation: mb-beacon 1.9s var(--mb-ease) infinite;
}
@keyframes mb-beacon {
  0% { transform: scale(.96); opacity: .9; box-shadow: 0 0 0 0 rgba(255, 140, 0, .45); }
  70% { transform: scale(1.06); opacity: 0; box-shadow: 0 0 0 14px rgba(255, 140, 0, 0); }
  100% { transform: scale(1.06); opacity: 0; }
}

/* ---------- press & hold (calm confirmation, no popups) ---------- */
.mb-hold { overflow: hidden; }
.mb-hold::before {
  content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: calc(var(--hold, 0) * 100%);
  background: rgba(255, 255, 255, .22); pointer-events: none;
}

/* ---------- tactile progress ---------- */
.mb-job { margin-top: var(--mb-2); display: none; }
.mb-job.is-on { display: block; }
.mb-job .mb-progress { height: 12px; position: relative; --mb-pulse-speed: 1.8s; }
.mb-job .mb-progress > i { box-shadow: 0 0 12px rgba(0, 229, 255, .45); animation: mb-glow var(--mb-pulse-speed) ease-in-out infinite; }
.mb-job .ticks { position: absolute; inset: 0; pointer-events: none; }
.mb-job .ticks s { position: absolute; top: 0; bottom: 0; width: 2px; background: var(--mb-bg); opacity: .8; }
.mb-job .ticks s:nth-child(1) { left: 25%; } .mb-job .ticks s:nth-child(2) { left: 50%; } .mb-job .ticks s:nth-child(3) { left: 75%; }
@keyframes mb-glow { 0%, 100% { filter: brightness(1); } 50% { filter: brightness(1.45); } }
.mb-job .mb-progress.is-cross { animation: mb-cross var(--mb-motion); }
@keyframes mb-cross { 0% { transform: scaleY(1); } 40% { transform: scaleY(1.9); } 100% { transform: scaleY(1); } }
.mb-job .meta { display: flex; justify-content: space-between; font-size: var(--mb-fs-small); color: var(--mb-dim); margin-top: var(--mb-1); }
.mb-job .marks { display: flex; gap: 6px; margin-top: 6px; }
.mb-job .marks span { width: 7px; height: 7px; border-radius: 50%; background: var(--mb-line); transition: background var(--mb-motion), transform var(--mb-motion); }
.mb-job .marks span.on { background: var(--mb-project-accent-1); transform: scale(1.3); }

/* ---------- toast (one sentence, 3000ms) ---------- */
.mb-toast {
  position: fixed; left: 50%; top: 28px; z-index: 60; max-width: calc(100% - 32px);
  transform: translate(-50%, -12px); opacity: 0; pointer-events: none;
  background: var(--mb-surface-2); border: 1px solid var(--mb-line); border-left: 3px solid var(--mb-project-accent-1);
  padding: var(--mb-1) var(--mb-2); border-radius: 12px; font-size: 14px;
  transition: opacity var(--mb-motion), transform var(--mb-motion);
}
.mb-toast.is-on { opacity: 1; transform: translate(-50%, 0); }
.mb-toast.is-bottom { top: auto; bottom: 24px; }

/* ---------- assistant 48px ---------- */
.mb-assist {
  position: fixed; z-index: 55; width: 48px; height: 48px; border-radius: 50%;
  border: 1px solid var(--mb-line); background: var(--mb-violet); color: #fff;
  font: 700 18px/1 var(--mb-font); cursor: pointer; display: grid; place-items: center;
  box-shadow: 0 6px 18px rgba(139, 92, 255, .35);
  transition: left var(--mb-motion), top var(--mb-motion), opacity var(--mb-motion), transform var(--mb-motion);
  padding: 0;
}
.mb-assist.is-tucked { opacity: .55; transform: translateX(26px); }
.mb-assist:active { transform: scale(.92); }

.mb-dtc { list-style: none; margin: var(--mb-1) 0 0; padding: 0; display: grid; gap: 6px; }
.mb-dtc li { display: flex; justify-content: space-between; background: var(--mb-surface-2); padding: var(--mb-1) var(--mb-2); border-radius: 10px; }
.mb-dtc .on { color: var(--mb-project-accent-1); }
details.mb-fold summary { cursor: pointer; color: var(--mb-project-accent-2); font-size: var(--mb-fs-small); padding: var(--mb-1) 0; }
.mb-lock { text-align: center; padding: var(--mb-6) var(--mb-2); color: var(--mb-dim); }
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
#include "secrets.h"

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
enum class Phase : uint8_t { Info, Backup, Enter, Erase, Write, Finish, End };

class FlashJob {
 public:
  JobKind kind = JobKind::None;
  JobState state = JobState::Idle;
  Phase phase = Phase::End;
  uint32_t total = 0;
  uint32_t done = 0;
  char msg[96] = "";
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
      case Phase::Finish: doFinish(); break;
      default: break;
    }
    k_.idleHook = nullptr;
    k_.byteGapUs = 0;
  }

  static void (*hook)();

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

  bool tx(uint8_t cmd, const uint8_t* d, size_t n, uint8_t* out, size_t& len, uint32_t to = cfg::RESP_TIMEOUT_MS * 2) {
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
    if (flashSize_ && flashSize_ != imgSize_) {
      char b[96];
      snprintf(b, sizeof(b), "ไฟล์ %luKB ไม่ตรงกับ ECU %luKB", (unsigned long)(imgSize_ / 1024), (unsigned long)(flashSize_ / 1024));
      return fail(b);
    }
    if (!recovery_ && !LittleFS.exists(cfg::F_BACKUP)) {
      if (!flashSize_) return fail("ECU ไม่ตอบขนาดแฟลช ไม่สามารถสำรองไฟล์เดิมได้");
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
    if (!tx(cfg::CMD_FLASH_SESSION, d, 1, out, n) || n < 2 || out[1] != cfg::SUB_ENTER) return fail("ECU ไม่ยอมเข้าโหมดแฟลช");
    setStage("erase");
    setMsg("กำลังลบแฟลช (รอสักครู่ ห้ามถอดไฟ)");
    phase = Phase::Erase;
  }

  void doErase() {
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
      char b[96];
      snprintf(b, sizeof(b), "เขียนล้มเหลวที่ 0x%06lX — ใช้ Recovery ทันที", (unsigned long)done);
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
    setMsg(recovery_ ? "กู้ชีพกล่องสำเร็จ" : "แฟลชสำเร็จ");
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
  bool request(uint8_t cmd, const uint8_t* data, size_t n, uint8_t* out, size_t& outLen,
               uint32_t timeoutMs = cfg::RESP_TIMEOUT_MS, uint8_t hdr = cfg::ECU_ADDR) {
    outLen = 0;
    if (n > 240) return false;
    uint8_t f[250];
    f[0] = hdr;
    f[1] = (uint8_t)(n + 4);
    f[2] = cmd;
    if (n) memcpy(f + 3, data, n);
    f[3 + n] = checksum(f, 3 + n);
    return exchange(f, 4 + n, out, outLen, timeoutMs);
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
    if (!exchange(f1, 4, out, n, 400)) return false;
    // 2) 72 05 00 F0 99 -> ECU identification
    const uint8_t d[1] = {0xF0};
    if (!request(cfg::CMD_ID_REQ, d, 1, out, n, 300)) return false;
    idLen = n > 16 ? 16 : n;
    memcpy(id, out, idLen);
    return true;
  }

  // Read a live table (0x11 / 0x17). out receives the data bytes after [cmd, table].
  bool readTable(uint8_t table, uint8_t* out, size_t& len) {
    uint8_t p[96];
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

  bool exchange(const uint8_t* f, size_t len, uint8_t* out, size_t& outLen, uint32_t timeoutMs) {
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
    uint8_t b;
    if (!readByte(r[0], timeoutMs)) { stats.err++; return false; }
    if (!readByte(r[1], cfg::BYTE_TIMEOUT_MS)) { stats.err++; return false; }
    size_t total = r[1];
    if (total < 4 || total > sizeof(r)) { stats.err++; return false; }
    for (size_t i = 2; i < total; i++) {
      if (!readByte(r[i], cfg::BYTE_TIMEOUT_MS)) { stats.err++; return false; }
    }
    (void)b;
    uint8_t sum = 0;
    for (size_t i = 0; i < total; i++) sum += r[i];
    if (sum != 0 || r[0] != cfg::ECU_REPLY) { stats.err++; return false; }
    outLen = total - 3;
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
    'ESP8266_Firmware/include/secrets.h': r'''// Generated by build_motorboy_ecu.py - unique per build. Keep private.
#pragma once

namespace secrets {
constexpr char WIFI_SSID[] = "@@SSID@@";
constexpr char WIFI_PASS[] = "@@PASS@@";
constexpr char APP_TOKEN[] = "@@TOKEN@@";
}  // namespace secrets
''',
    'ESP8266_Firmware/src/main.cpp': r'''// MotorBoy ECU Ecosystem - ESP8266 firmware
// Hidden-SSID AP + app-exclusive HTTP API + Honda K-Line + Flash engine + dual OTA.
#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <ESP8266WebServer.h>
#include <LittleFS.h>
#include <Updater.h>
#include <ArduinoJson.h>

#include "config.h"
#include "kline.h"
#include "checksum.h"
#include "livemap.h"
#include "ecu_flash.h"

extern "C" uint32_t _FS_start;
extern "C" uint32_t _FS_end;

static ESP8266WebServer server(80);
static KLine kline;
static FlashJob job(kline);
static live::Data liveData;

void (*FlashJob::hook)() = nullptr;

static bool ecuConnected = false;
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
static bool tokenEquals(const String& v) {
  const char* t = secrets::APP_TOKEN;
  size_t n = strlen(t);
  if (v.length() != n) return false;
  uint8_t d = 0;
  for (size_t i = 0; i < n; i++) d |= (uint8_t)(v[i] ^ t[i]);
  return d == 0;
}

// Every request must carry the app header (or token). Normal browsers do not -> 403.
static bool authorized() {
  if (server.hasHeader("X-MotorBoy-App") && tokenEquals(server.header("X-MotorBoy-App"))) return true;
  if (server.hasHeader("X-MotorBoy-Token") && tokenEquals(server.header("X-MotorBoy-Token"))) return true;
  if (server.hasArg("token") && tokenEquals(server.arg("token"))) return true;
  return false;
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
  DynamicJsonDocument d(1024);
  d["ver"] = MOTORBOY_VERSION;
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
  ecuConnected = kline.initEcu(ecuId, ecuIdLen);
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
  String err;
  if (!ecuConnected) return sendErr(503, "ยังไม่ได้เชื่อมต่อ ECU");
  liveOn = false;
  if (!job.startDump(err)) return sendErr(409, err);
  sendOk();
}

static void apiFlashStart() {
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
static void livePoll() {
  if (!ecuConnected || !liveOn) return;
  uint32_t now = millis();
  if (now - lastPoll < 110) return;
  lastPoll = now;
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
static void setupWifi() {
  WiFi.persistent(false);
  WiFi.mode(WIFI_AP);
  WiFi.softAPConfig(IPAddress(192, 168, 4, 1), IPAddress(192, 168, 4, 1), IPAddress(255, 255, 255, 0));
  WiFi.softAP(secrets::WIFI_SSID, secrets::WIFI_PASS, cfg::WIFI_CHANNEL, cfg::WIFI_HIDDEN, cfg::WIFI_MAX_CLIENTS);
}

void setup() {
  Serial1.begin(115200);  // debug on GPIO2 (UART0 is used by K-Line)
  Serial1.printf("\nMotorBoy ECU %s\n", MOTORBOY_VERSION);
  if (!LittleFS.begin()) {
    LittleFS.format();
    LittleFS.begin();
  }
  liveData.load();
  setupWifi();
  kline.begin();
  FlashJob::hook = serveIdle;

  server.collectHeaders("X-MotorBoy-App", "X-MotorBoy-Token");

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
  if (rebootAt && (int32_t)(millis() - rebootAt) >= 0) {
    delay(50);
    ESP.restart();
  }
}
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
}


# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------
def log(msg):
    print("[motorboy] " + msg, flush=True)


def rand_string(n, alphabet):
    return "".join(secrets.choice(alphabet) for _ in range(n))


def validate_ssid(v):
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,32}", v):
        raise SystemExit("SSID must be 4-32 chars of A-Z a-z 0-9 _ -")
    return v


def validate_pass(v):
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,63}", v):
        raise SystemExit("Wi-Fi password must be 8-63 chars of A-Z a-z 0-9 _ -")
    return v


def validate_token(v):
    if not re.fullmatch(r"[A-Za-z0-9]{16,64}", v):
        raise SystemExit("Token must be 16-64 alphanumeric chars")
    return v


def load_or_create_secrets(pkg_dir, args):
    info_path = os.path.join(pkg_dir, "BUILD_INFO.json")
    saved = {}
    if os.path.isfile(info_path) and not args.new_secrets:
        try:
            with open(info_path, "r", encoding="utf-8") as f:
                saved = json.load(f)
            log("re-using secrets from existing BUILD_INFO.json")
        except (OSError, ValueError):
            saved = {}
    alnum = string.ascii_letters + string.digits
    ssid = args.ssid or saved.get("SSID") or ("MB-" + rand_string(8, string.ascii_uppercase + string.digits))
    pw = args.password or saved.get("PASS") or rand_string(20, alnum)
    token = args.token or saved.get("TOKEN") or rand_string(32, alnum)
    ota = args.ota_url if args.ota_url is not None else saved.get("OTA_URL", "")
    return {
        "SSID": validate_ssid(ssid),
        "PASS": validate_pass(pw),
        "TOKEN": validate_token(token),
        "OTA_URL": ota.strip(),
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
        "Hidden SSID : %(SSID)s\n"
        "Wi-Fi pass  : %(PASS)s\n"
        "App token   : %(TOKEN)s   (header X-MotorBoy-App)\n"
        "OTA manifest: %(OTA)s\n\n"
        "KEEP THIS FILE PRIVATE. Firmware and APK built from this folder share these values.\n"
    ) % dict(ctx, when=datetime.now().strftime("%Y-%m-%d %H:%M"), OTA=ctx["OTA_URL"] or "(disabled)")
    with open(os.path.join(pkg_dir, "BUILD_INFO.txt"), "w", encoding="utf-8") as f:
        f.write(txt)


def self_check(pkg_dir):
    """Static sanity checks on the generated tree."""
    problems = []
    for rel in FILES:
        if not os.path.isfile(os.path.join(pkg_dir, *rel.split("/"))):
            problems.append("missing " + rel)
    node = shutil.which("node")
    if node:
        data = os.path.join(pkg_dir, "ESP8266_Firmware", "data")
        for name in ("adapter.js", "app.js"):
            r = subprocess.run([node, "--check", os.path.join(data, name)], capture_output=True, text=True)
            if r.returncode != 0:
                problems.append("JS syntax error in %s: %s" % (name, r.stderr.strip()))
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
    gw = os.path.join(app_dir, "gradlew.bat" if os.name == "nt" else "gradlew")
    gradle = gw if os.path.isfile(gw) else shutil.which("gradle")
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
    ap.add_argument("--ssid", help="hidden SSID (default: random MB-XXXXXXXX)")
    ap.add_argument("--password", help="Wi-Fi password, 8-63 chars (default: random)")
    ap.add_argument("--token", help="app token for X-MotorBoy-App (default: random 32 chars)")
    ap.add_argument("--ota-url", default=None, help="manifest.json URL for internet OTA download (default: disabled)")
    ap.add_argument("--new-secrets", action="store_true", help="ignore saved BUILD_INFO.json and generate fresh secrets")
    ap.add_argument("--no-zip", action="store_true", help="do not create the .zip")
    ap.add_argument("--build", action="store_true", help="build firmware, LittleFS image and APK")
    ap.add_argument("--upload", action="store_true", help="upload firmware + LittleFS to the ESP8266 via USB")
    ap.add_argument("--port", help="serial port for --upload (e.g. COM5 or /dev/ttyUSB0)")
    args = ap.parse_args()

    out_dir = os.path.abspath(args.out)
    pkg_dir = os.path.join(out_dir, PACKAGE)
    os.makedirs(pkg_dir, exist_ok=True)

    ctx = load_or_create_secrets(pkg_dir, args)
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

    log("SSID=%s  (hidden)   see BUILD_INFO.txt for password/token" % ctx["SSID"])
    log("done.")


if __name__ == "__main__":
    main()
