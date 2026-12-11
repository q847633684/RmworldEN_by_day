import os, re, sys, io, collections

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
MD = r"C:\Users\21061\Downloads\final_cleanup_fixes.md"
ROOT = r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\Vanilla-Expanded-ZH"

entries = []  # (file, tag, raw_value_inner, line_no)
cur_file = None
with open(MD, encoding="utf-8") as f:
    for ln, raw in enumerate(f, 1):
        line = re.sub(r"^\s*\d+\|", "", raw.rstrip("\r\n")).strip()
        m = re.search(r"`(1\.7/[^`]+\.xml)`", line)
        if m and line.startswith("#"):
            cur_file = m.group(1)
            continue
        m = re.match(r"^<([A-Za-z0-9_.\-]+)>(.*)</\1>$", line)
        if m and cur_file:
            entries.append((cur_file, m.group(1), m.group(2), ln))

print("md entries:", len(entries))

stats = collections.Counter()
rows = []
for file, tag, val, ln in entries:
    path = os.path.join(ROOT, *file.split("/"))
    if not os.path.isfile(path):
        stats["NOFILE"] += 1
        rows.append(("NOFILE", file, tag, val, None))
        continue
    text = open(path, encoding="utf-8-sig").read()
    ms = list(re.finditer(r"<%s>(.*?)</%s>" % (re.escape(tag), re.escape(tag)), text, re.S))
    if len(ms) == 0:
        stats["NOTAG"] += 1
        rows.append(("NOTAG", file, tag, val, None))
        continue
    if len(ms) > 1:
        stats["MULTI"] += 1
    cur = ms[0].group(1)
    if cur == val:
        stats["same"] += 1
    else:
        stats["differs"] += 1
        rows.append(("DIFF", file, tag, val, cur))

print(dict(stats))
print("---- DIFF rows ----")
for kind, file, tag, val, cur in rows:
    if kind == "DIFF":
        print(f"{tag} | now={cur[:80]!r} | new={val[:80]!r}")
    else:
        print(kind, file, tag, val[:60])
