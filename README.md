# Alian ECU — Android Native App (`MotorBoy-Studio-Tech`)

Native Kotlin & Jetpack Compose Android application (`com.aistudio.motorboyecu.mb41kx`) for the **MotorBoy DocTor S.1 / ESP8266 K-Line ECU Ecosystem (V4.1)**, built with Material Design 3, per-socket multi-network routing, USB OTG Host monitoring, and an interactive Demo Simulator.

> Full technical & user documentation: [`docs/ANDROID_APP.md`](docs/ANDROID_APP.md) · Thai User Manual: [`docs/USER_MANUAL.md`](docs/USER_MANUAL.md)

## Core Features

- **Alian ECU · MotorBoy-Studio-Tech Branding & Calm UI**: Dark obsidian aesthetic (`#0A0A12`) with bundled `Noto Sans Thai` + `JetBrains Mono` typography, `Alian ECU` accent-underlined header with `MotorBoy-Studio-Tech` sub-brand, 7dp peripheral Calm Technology cue dots (clock, car battery, phone battery, K-Line link), 48dp contextual assistant, and 3-second single-sentence non-blocking status banner.
- **Live Telemetry, K-Line Heartbeat & Customization Panel**:
  - Real-time RPM hero readout, Compose Canvas K-Line heartbeat waveform (`fast ≤ 150 ms`, `slow > 150 ms`, `silent`), and live sensor grid (`TPS`, `BAT`, `ECT`, `O2`, `IGN`, `INJ`, `RTT`).
  - Persistent **Telemetry Customization Panel** (`TelemetryCustomizeSheet`) to adjust RPM/TPS/ECT/BAT/O2/INJ gauge limits, battery warning/critical & ECT/RPM alert thresholds, and choose which sensor cards appear (`CredentialStore` persistence).
- **5-Step Sequential Beacon Flasher**: Connect ECU, Dump `.bin` backup, Pick `.bin` (32–384 KB via Android SAF `OpenDocument` or built-in demo images), SUM16/SUM32 complement checksum verification & repair (`ChecksumEngine`), and press-and-hold Flash & Safe-Speed Recovery with 25/50/75/100% tactile progress haptics.
- **Diagnostics & Health Scan**: Honda K-Line MIL DTC reader/clear, 10-second live sensor health evaluator (`HealthEvaluator`), and `/api/map` channel calibration table viewer.
- **Collision-Free Multi-Network, USB OTG & Wi-Fi Sharing**:
  - **ECU Wi-Fi + 4G/5G Coexistence**: `WifiConnector` binds ESP8266 traffic (`192.168.4.1`) per-socket (`EcuNetwork.network?.openConnection(url)`) without calling `bindProcessToNetwork`, while keeping a `TRANSPORT_CELLULAR` keep-alive request active so mobile internet does not drop.
  - **Wi-Fi Sharing (Hotspot)**: `ConnectivityHub` supports in-app `LocalOnlyHotspot` start/stop with runtime permission checks (`NEARBY_WIFI_DEVICES` on Android 13+ / `ACCESS_FINE_LOCATION` on Android 8–12) plus quick fallback to Android Hotspot & Wireless Settings.
  - **USB OTG Host**: `UsbOtgManager` detects connected USB-Serial adapters (`CH340/CH341`, `CP210x`, `FTDI`, `Prolific`, `Espressif`, `Arduino`) and USB Mass Storage devices, displaying VID:PID status and handling explicit `FLAG_MUTABLE` runtime USB permission prompts.
  - **Dual-OTA**: `OtaManager` enforces `https://` manifest URLs, routes OTA downloads strictly over validated internet/cellular networks (`EcuNetwork.internetNetwork`), verifies SHA-256 checksums, and stages files atomically before pushing offline to ESP8266 `/update`.
- **Built-in Demo Simulator**: Full interactive simulator mode (`DEMO SIM`) with live controls for K-Line response speed, car battery voltage, phone battery level, and night cue state.

## Tech Stack & Requirements

- **Language / UI**: Kotlin 2.2.21 · Jetpack Compose (BOM `2025.05.00`) · Material 3 · Coil 3
- **SDK**: `minSdk 26` (Android 8.0) · `compileSdk 36` · `targetSdk 36`
- **Build System**: AGP 9.1.1 · Gradle Wrapper

## Build & Verify

```bash
./gradlew :app:assembleDebug       # Debug APK
./gradlew :app:assembleRelease     # Release APK (with ProGuard/R8 rules & lintVitalRelease)
./gradlew :app:lintDebug           # Full Android Lint check
```
