#!/usr/bin/env python3
"""Check the profile repository layout. Run in CI and before committing.

  profiles/ecu_profiles.json           master database (schema check)
  profiles/dumps/<ECMID>/read0_*.bin   one read before repair per ECM ID
  profiles/dumps/<ECMID>/read1_*.bin   one read after repair per ECM ID

File name rule for dumps:
  <read0|read1>_<ECU code or NOECU>_<ECM ID hex>_<CS<offset hex, 4 digits> or NOCS>.bin
  e.g. read0_31FE2A10_0A1B2C_CS1F2E.bin  (CS part is hex, 4 or more digits, no 0x)
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
PROFILES = os.path.join(ROOT, "profiles")
NAME = re.compile(r"^(read[01])_([A-Z0-9-]+|NOECU)_([0-9A-F]+)_(CS[0-9A-F]{4,}|NOCS)\.bin$")
HEX = re.compile(r"^[0-9A-F]+$")
STATUS = {"seed", "verified"}


def main():
    errors = []
    db = os.path.join(PROFILES, "ecu_profiles.json")
    data = json.load(open(db, encoding="utf-8"))
    if data.get("schema") != 1:
        errors.append("ecu_profiles.json: schema must be 1")
    seen = set()
    for i, p in enumerate(data.get("profiles", [])):
        where = "profiles[%d]" % i
        for key in ("id", "ecmId", "model", "year", "status", "source"):
            if not p.get(key):
                errors.append("%s: missing %s" % (where, key))
        if p.get("id") in seen:
            errors.append("%s: duplicate id %s" % (where, p.get("id")))
        seen.add(p.get("id"))
        if p.get("ecmId") and not HEX.match(p["ecmId"]):
            errors.append("%s: ecmId must be uppercase hex" % where)
        if p.get("status") not in STATUS:
            errors.append("%s: status must be seed or verified" % where)
        if p.get("status") == "verified" and p.get("checksumOffset") is None:
            errors.append("%s: verified profile needs checksumOffset" % where)

    dumps = os.path.join(PROFILES, "dumps")
    for ecm in sorted(os.listdir(dumps)) if os.path.isdir(dumps) else []:
        d = os.path.join(dumps, ecm)
        if not os.path.isdir(d) or ecm.startswith("."):
            continue
        if not HEX.match(ecm):
            errors.append("dumps/%s: folder name must be the uppercase ECM ID" % ecm)
        states = []
        for name in sorted(os.listdir(d)):
            if name.startswith("."):
                continue
            m = NAME.match(name)
            if not m:
                errors.append("dumps/%s/%s: bad file name (see profiles/README.md)" % (ecm, name))
                continue
            if m.group(3) != ecm:
                errors.append("dumps/%s/%s: ECM ID in name does not match folder" % (ecm, name))
            states.append(m.group(1))
        for s in ("read0", "read1"):
            if states.count(s) > 1:
                errors.append("dumps/%s: more than one %s file" % (ecm, s))
    if errors:
        print("\n".join(errors))
        sys.exit(1)
    print("profiles OK: %d profile(s)" % len(data.get("profiles", [])))


if __name__ == "__main__":
    main()
