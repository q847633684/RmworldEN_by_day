import json, os, re, sys, io, glob
import xml.etree.ElementTree as ET

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

MD = r"C:\Users\21061\Downloads\short_untranslated_fixes.md"
ROOT = r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\Vanilla-Expanded-ZH"
ZH_DIR = r"C:\Users\21061\Desktop\RmworldEN_by_day\work\zh_todo"
APPLY = "--apply" in sys.argv

# entries where the user's version is replaced by my version (keep mine)
KEEP_MINE = {
    ("1.7/Vanilla Genetics Expanded/Mods/RimBees/Languages/ChineseSimplified/DefInjected/BodyPartDef/BodyParts_RimBees.xml", "RB_SmallInsectLeg.label"),
    ("1.7/Vanilla Genetics Expanded/Languages/ChineseSimplified/DefInjected/PawnKindDef/Races_Animal_ColossalHybrids.xml", "GR_Thrumwolf.lifeStages.0.label"),
    ("1.7/Vanilla Gravship Expanded - Chapter 1/Languages/ChineseSimplified/DefInjected/WorkGiverDef/WorkGivers.xml", "VGE_DoBillsCook.gerund"),
    ("1.7/Vanilla Gravship Expanded - Chapter 1/Languages/ChineseSimplified/DefInjected/WorkGiverDef/WorkGivers.xml", "VGE_DoBillsMachiningTable.gerund"),
    ("1.7/Vanilla Gravship Expanded - Chapter 1/Languages/ChineseSimplified/DefInjected/WorkGiverDef/WorkGivers.xml", "VGE_DoBillsMakeApparel.gerund"),
    ("1.7/Vanilla Gravship Expanded - Chapter 1/Languages/ChineseSimplified/DefInjected/WorkGiverDef/WorkGivers.xml", "VGE_DoBillsMakeWeapons.gerund"),
    ("1.7/Vanilla Gravship Expanded - Chapter 1/Languages/ChineseSimplified/DefInjected/WorkGiverDef/WorkGivers.xml", "VGE_OperateScannerCluster.gerund"),
    ("1.7/Vanilla Backstories Expanded/Languages/ChineseSimplified/DefInjected/BackstoryDef/Vanilla_Expanded_Backstories.xml", "VBE_OldWarSurvivor.title"),
}


def parse_md():
    user = []
    cur_file = None
    pending_en = None
    with open(MD, encoding="utf-8") as f:
        for raw in f:
            line = re.sub(r"^\s*\d+\|", "", raw.rstrip("\r\n"))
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
                user.append((cur_file, m.group(1), pending_en, m.group(2)))
                pending_en = None
    return user


def load_mine():
    items = json.load(open(os.path.join(ZH_DIR, "all.json"), encoding="utf-8"))
    zh = {}
    for p in sorted(glob.glob(os.path.join(ZH_DIR, "zh_*.tsv"))):
        for line in open(p, encoding="utf-8"):
            line = line.rstrip("\r\n")
            if line.strip():
                parts = line.split("\t")
                zh[int(parts[0])] = parts[-1]
    return {(it["file"], it["tag"]): zh[it["idx"]] for it in items}


def main():
    user = parse_md()
    mine = load_mine()
    plan = []
    for file, tag, en, uzh in user:
        key = (file, tag)
        if key in KEEP_MINE:
            continue
        if key not in mine:
            print("NOT IN MINE", key)
            continue
        if mine[key] == uzh:
            continue  # identical already
        plan.append((file, tag, mine[key], uzh))
    print("to replace with user version:", len(plan))
    print("kept mine (flagged):", len(KEEP_MINE))

    by_file = {}
    for file, tag, old, new in plan:
        by_file.setdefault(file, []).append((tag, old, new))

    errors = 0
    for file, reps in by_file.items():
        path = os.path.join(ROOT, *file.split("/"))
        raw = open(path, "rb").read()
        bom = raw.startswith(b"\xef\xbb\xbf")
        text = raw.decode("utf-8-sig")
        for tag, old, new in reps:
            pat = "<%s>%s</%s>" % (tag, old, tag)
            n = text.count(pat)
            if n != 1:
                print("COUNT", n, file, tag)
                errors += 1
                continue
            text = text.replace(pat, "<%s>%s</%s>" % (tag, new, tag))
        if APPLY:
            ET.fromstring(text.encode("utf-8"))  # validate
            data = text.encode("utf-8")
            if bom:
                data = b"\xef\xbb\xbf" + data
            open(path, "wb").write(data)
    print("errors:", errors, "files:", len(by_file), "APPLY" if APPLY else "DRY")


if __name__ == "__main__":
    main()
