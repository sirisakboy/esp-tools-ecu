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
#@@FILES@@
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
