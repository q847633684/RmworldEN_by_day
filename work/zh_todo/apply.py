import json, os, re, sys, glob
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape, unescape

ZH_DIR = r"C:\Users\21061\Desktop\RmworldEN_by_day\work\zh_todo"
ALL_JSON = os.path.join(ZH_DIR, "all.json")
ROOT = r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\Vanilla-Expanded-ZH"
APPLY = "--apply" in sys.argv

ENT = {"&quot;": '"', "&apos;": "'"}
ESC_RE = re.compile(r"&(lt|gt|amp|quot|apos);")


def load_zh():
    zh = {}
    for p in sorted(glob.glob(os.path.join(ZH_DIR, "zh_*.tsv"))):
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.rstrip("\r\n")
                if not line.strip():
                    continue
                parts = line.split("\t")
                zh[int(parts[0])] = parts[-1]
    return zh


def to_raw(text):
    # translation may already be XML-escaped (e.g. rulepack "-&gt;")
    if ESC_RE.search(text):
        return text
    return escape(text)


def main():
    with open(ALL_JSON, encoding="utf-8") as f:
        items = json.load(f)
    zh = load_zh()

    by_file = {}
    for it in items:
        by_file.setdefault(it["file"], []).append(it)

    stats = {"changed": 0, "identity": 0, "mismatch": 0, "no_zh": 0}
    mismatches = []
    touched = []

    for rel, its in by_file.items():
        path = os.path.join(ROOT, *rel.split("/"))
        if not os.path.isfile(path):
            mismatches.append(("NOFILE", rel))
            stats["mismatch"] += len(its)
            continue
        raw = open(path, "rb").read()
        bom = raw.startswith(b"\xef\xbb\xbf")
        text = raw.decode("utf-8-sig")
        lines = text.split("\n")  # keep \r at line end; handled by regex
        changed_here = 0
        for it in its:
            idx = it["idx"]
            if idx not in zh:
                stats["no_zh"] += 1
                continue
            tr = to_raw(zh[idx].strip() if False else zh[idx])
            if tr == it["en"]:
                stats["identity"] += 1
                continue
            ln = it["line"] - 1
            if ln < 0 or ln >= len(lines):
                stats["mismatch"] += 1
                mismatches.append(("LINE_RANGE", rel, it["line"], it["tag"]))
                continue
            tag = re.escape(it["tag"])
            m = re.match(r"^(\s*<%s>)(.*?)(</%s>)(\s*)$" % (tag, tag), lines[ln])
            if not m:
                stats["mismatch"] += 1
                mismatches.append(("NO_MATCH", rel, it["line"], it["tag"], lines[ln][:120]))
                continue
            if m.group(2) != it["en"]:
                stats["mismatch"] += 1
                mismatches.append(("VALUE_DIFF", rel, it["line"], it["tag"], m.group(2)[:80], it["en"][:80]))
                continue
            cr = "\r" if lines[ln].endswith("\r") else ""
            body = lines[ln].rstrip("\r")
            m = re.match(r"^(\s*<%s>)(.*?)(</%s>)(\s*)$" % (tag, tag), body)
            new_line = m.group(1) + tr + m.group(3) + m.group(4) + cr
            lines[ln] = new_line
            stats["changed"] += 1
            changed_here += 1
        if changed_here:
            touched.append((path, changed_here))
            if APPLY:
                out = "\n".join(lines)
                data = out.encode("utf-8")
                if bom:
                    data = b"\xef\xbb\xbf" + data
                # validate XML before writing
                try:
                    ET.fromstring(out.encode("utf-8"))
                except ET.ParseError as e:
                    print("PARSE FAIL, not written:", rel, e)
                    stats["mismatch"] += changed_here
                    stats["changed"] -= changed_here
                    continue
                with open(path, "wb") as f:
                    f.write(data)

    print("MODE:", "APPLY" if APPLY else "DRY RUN")
    print("stats:", stats)
    print("files touched:", len(touched))
    for m in mismatches[:40]:
        print("MISMATCH", m)
    print("total mismatches:", len(mismatches))


if __name__ == "__main__":
    main()
