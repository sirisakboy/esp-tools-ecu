# MotorBoy ECU — Android Native App (DocTor S.1)

Native Kotlin & Jetpack Compose Android application for the **MotorBoy ECU Ecosystem V4.1**, rewritten from the web/preview project while preserving all hardware integration and diagnostic workflows.

## Core Features

- **MotorBoy Central V4.1 Balanced UI**: Dark obsidian aesthetic (`#0A0A12`) with bundled `Noto Sans Thai` + `JetBrains Mono` typography, 7dp peripheral Calm Technology cue dots (clock, car battery, phone battery, K-Line link), 48dp contextual assistant, and 3-second single-sentence non-blocking status banner.
- **Live Telemetry & K-Line Heartbeat**: Real-time RPM hero readout, Compose Canvas K-Line heartbeat waveform driven by ECU response timing (`silent`, `fast ≤ 150 ms`, `slow > 150 ms`), and live TPS, BAT, ECT, O2, IGN, and INJ sensor grid.
- **5-Step Sequential Beacon Flasher**: Connect ECU, Dump `.bin` backup, Pick `.bin` (32–384 KB via Android SAF or built-in demo images), SUM16/SUM32 complement checksum verification & repair (`ChecksumEngine`), and Calm Technology press-and-hold Flash & Safe-Speed Recovery with 25/50/75/100% tactile progress haptics.
- **Diagnostics & Health Scan**: Honda K-Line MIL DTC reader/clear, 10-second live sensor health evaluator (`HealthEvaluator`), and `/api/map` channel calibration table viewer.
- **Hardware Wi-Fi, First-Time Setup & Dual-OTA**: Dual-version `WifiConnector` (Android 8–9 `WifiConfiguration` and Android 10+ `WifiNetworkSpecifier`), `MB-SETUP` provisioning with `CredentialStore`, `MediaStore` `.bin` downloads to `Download/MotorBoy`, and Dual-OTA manifest download (4G/5G + SHA-256) + offline push to ESP8266 `/update`.
- **Built-in Demo Simulator**: Full interactive simulator mode with live controls for K-Line response speed, car battery voltage, phone battery level, and night cue state.

## Build & Run

```bash
./gradlew :app:assembleDebug
```
