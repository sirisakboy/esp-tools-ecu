#!/usr/bin/env python3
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
