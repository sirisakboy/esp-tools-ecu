#!/usr/bin/env python3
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
