#!/usr/bin/env python3
"""Generate the sample package offered by the website (src/assets/*.zip).

Runs the generated builder into a temp folder with fresh secrets and copies
the resulting zip into src/assets. Run automatically by npm prebuild/predev.
"""
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = "MotorBoy_ECU_Ecosystem_V4.1"
DEST = os.path.join(ROOT, "src", "assets", PACKAGE + ".zip")


def main():
    tmp = tempfile.mkdtemp(prefix="mb-sample-")
    try:
        cmd = [sys.executable, os.path.join(ROOT, "build_motorboy_ecu.py"),
               "--out", tmp, "--new-secrets"]
        subprocess.run(cmd, check=True, cwd=ROOT)
        src = os.path.join(tmp, PACKAGE + ".zip")
        if not os.path.isfile(src):
            sys.exit("sample zip was not produced: " + src)
        shutil.copy2(src, DEST)
        print("sample zip ->", os.path.relpath(DEST, ROOT))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
