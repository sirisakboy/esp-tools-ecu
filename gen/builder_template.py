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
#@@FILES@@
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
