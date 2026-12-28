# UI v2 tests (jsdom)

Runs `ecu_src/ESP8266_Firmware/ui_v2/index.html` in jsdom. Not part of the firmware build.

    cd tests/ui_v2 && npm install --no-save jsdom@24
    node run.cjs                 # demo mode on file:// (26 checks)
    BAT=13.9 node mock_env.cjs &  # mock REST firmware on :8765
    node run_live.cjs            # token auth, live values, link-down fallback
    kill %1
    BAT=11.9 PORT=8766 node mock_env.cjs &
    node run_lowbat.cjs          # battery < 12.2 V locks WRITE

Click-through of every button (needs the static server running):

    cd ecu_src/ESP8266_Firmware/ui_v2 && python3 -m http.server 8080 &
    cd tests/ui_v2 && BASE=http://127.0.0.1:8080/index.html node buttons.cjs

## HEALTH scan (`run_health.cjs`)
Starts its own mock per case (ports 8790+) and runs the real 10 s scan in jsdom.
Mock `MODE`: `swing` (healthy), `flat` (O2/TPS frozen while RPM steady), `stuck` (TPS frozen while RPM sweeps). `BAT` sets battery volts. `ERRPCT` sets percent of live requests that fail.
Run: `NODE_PATH=/tmp/uitest/node_modules node run_health.cjs`

`run_live.cjs` needs a mock on :8765 (`PORT=8765 node mock_env.cjs`). `run_lowbat.cjs` needs a mock on :8766 with `BAT=11.9`.

## Real-mode behaviour (current)
- The page no longer switches to fake data on its own. A 404 from `/api/status` or repeated link failures show a status message.
- DEMO runs only on `file://` or with `?demo=1`. `buttons.cjs` uses `?demo=1` by default.
- `run_ota.cjs` checks the OTA card and the `MOTORBOY.PROJECT.GARAGE.nativeEvent` hook with a stubbed `window.MotorBoyNative`.
