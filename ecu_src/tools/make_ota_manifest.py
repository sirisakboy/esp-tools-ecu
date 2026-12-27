#!/usr/bin/env python3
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
