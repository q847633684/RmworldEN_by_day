import json, os, re, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

MD = r"C:\Users\21061\Downloads\short_untranslated_fixes.md"
ROOT = r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\Vanilla-Expanded-ZH"
ZH_DIR = r"C:\Users\21061\Desktop\RmworldEN_by_day\work\zh_todo"

# --- parse user md ---
user = []  # (file, tag, en, zh)
cur_file = None
pending_en = None
with open(MD, encoding="utf-8") as f:
    for raw in f:
        line = raw.rstrip("\r\n")
        line = re.sub(r"^\s*\d+\|", "", line)  # strip any leading line-number artifacts
        m = re.match(r"^## `(.+)`\s*$", line)
        if m:
            cur_file = m.group(1)
            pending_en = None
            continue
        m = re.match(r"^<!-- EN: (.*) -->\s*$", line)
        if m:
            pending_en = m.group(1)
            continue
        m = re.match(r"^<([A-Za-z0-9_.\-]+)>(.*)</\1>\s*$", line)
        if m and cur_file:
            tag, zh = m.group(1), m.group(2)
            user.append((cur_file, tag, pending_en, zh))
            pending_en = None

print("user entries:", len(user))

# --- workspace current values ---
def ws_value(file, tag):
    path = os.path.join(ROOT, *file.split("/"))
    if not os.path.isfile(path):
        return None, "NOFILE"
    text = open(path, encoding="utf-8-sig").read()
    m = re.search(r"<%s>(.*?)</%s>" % (re.escape(tag), re.escape(tag)), text)
    if not m:
        return None, "NOTAG"
    return m.group(1), "OK"

# --- my applied translations from all.json + zh tsv ---
items = json.load(open(os.path.join(ZH_DIR, "all.json"), encoding="utf-8"))
import glob
zh = {}
for p in sorted(glob.glob(os.path.join(ZH_DIR, "zh_*.tsv"))):
    for line in open(p, encoding="utf-8"):
        line = line.rstrip("\r\n")
        if not line.strip():
            continue
        parts = line.split("\t")
        zh[int(parts[0])] = parts[-1]
mine = {}
for it in items:
    mine[(it["file"], it["tag"])] = (zh[it["idx"]], it["en"])

same_user_ws = 0
same_mine = 0
diff_rows = []
missing_in_mine = []
not_found = []
for file, tag, en, uzh in user:
    wv, st = ws_value(file, tag)
    if st != "OK":
        not_found.append((st, file, tag))
        continue
    if wv == uzh:
        same_user_ws += 1
    if (file, tag) in mine:
        mz = mine[(file, tag)][0]
        if mz == uzh:
            same_mine += 1
        else:
            diff_rows.append((file, tag, en, mz, uzh, wv))
    else:
        missing_in_mine.append((file, tag, en, uzh, wv))

print("user entries present in workspace:", len(user) - len(not_found))
print("workspace already == user zh:", same_user_ws)
print("my translation == user zh:", same_mine)
print("my translation != user zh:", len(diff_rows))
print("user entries not in my 2693 list (already translated / other):", len(missing_in_mine))
print("not found in workspace:", len(not_found))
for nf in not_found[:20]:
    print("  NF", nf)

print("\n=== DIFFERENCES (file | tag | EN | mine | user) ===")
for file, tag, en, mz, uz, wv in diff_rows:
    print(f"{os.path.basename(file)} | {tag} | EN={en} | 我的={mz} | 你的={uz} | 工作区现值={wv}")

print("\n=== user entries not in my list ===")
for file, tag, en, uz, wv in missing_in_mine:
    print(f"{os.path.basename(file)} | {tag} | EN={en} | 你的={uz} | 工作区现值={wv}")
