import os, shutil, sys
# The app ships a copy of the profile database. profiles/ecu_profiles.json is the only source.
os.makedirs("ecu_src/Android_App_Kotlin/app/src/main/assets", exist_ok=True)
shutil.copyfile("profiles/ecu_profiles.json", "ecu_src/Android_App_Kotlin/app/src/main/assets/ecu_profiles.json")
SRC = "ecu_src"
tpl = open("gen/builder_template.py", encoding="utf-8").read()
entries = []
for base, dirs, files in os.walk(SRC):
    dirs.sort()
    for n in sorted(files):
        full = os.path.join(base, n)
        rel = os.path.relpath(full, SRC).replace(os.sep, "/")
        try:
            text = open(full, encoding="utf-8").read()
        except UnicodeDecodeError:
            # binary files (e.g. gradle-wrapper.jar) cannot be embedded as text templates
            print("skip binary:", rel)
            continue
        if "'''" in text:
            sys.exit("triple quote in " + rel)
        if "\r" in text:
            sys.exit("CR in " + rel)
        if text.endswith("\\") or text.endswith("\\\n") and False:
            sys.exit("trailing backslash in " + rel)
        entries.append((rel, text))
body = []
for rel, text in entries:
    body.append("    %r: r'''%s''',\n" % (rel, text))
out = tpl.replace("#@@FILES@@\n", "".join(body))
open("build_motorboy_ecu.py", "w", encoding="utf-8").write(out)
print(len(entries), "files embedded")

# Keep the UI copy used by the website in sync (src/assets is generated, never hand-edited).
open("src/assets/build_motorboy_ecu.py.txt", "w", encoding="utf-8").write(out)
print("synced src/assets/build_motorboy_ecu.py.txt")
