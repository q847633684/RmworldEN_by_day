import os, re, sys, io
import xml.etree.ElementTree as ET

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
MD = r"C:\Users\21061\Downloads\final_cleanup_fixes.md"
ROOT = r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\Vanilla-Expanded-ZH"
APPLY = "--apply" in sys.argv


def parse_md():
    entries = []
    cur_file = None
    with open(MD, encoding="utf-8") as f:
        for raw in f:
            line = re.sub(r"^\s*\d+\|", "", raw.rstrip("\r\n")).strip()
            m = re.search(r"`(1\.7/[^`]+\.xml)`", line)
            if m and line.startswith("#"):
                cur_file = m.group(1)
                continue
            m = re.match(r"^<([A-Za-z0-9_.\-]+)>(.*)</\1>$", line)
            if m and cur_file:
                entries.append((cur_file, m.group(1), m.group(2)))
    return entries


def main():
    entries = parse_md()
    by_file = {}
    for f, tag, val in entries:
        by_file.setdefault(f, []).append((tag, val))

    changed = skipped_same = errors = 0
    for f, items in by_file.items():
        path = os.path.join(ROOT, *f.split("/"))
        raw = open(path, "rb").read()
        bom = raw.startswith(b"\xef\xbb\xbf")
        text = raw.decode("utf-8-sig")
        for tag, val in items:
            new = val.replace("->", "-&gt;")
            if "<" in new or re.search(r"&(?!gt;|lt;|amp;|quot;|apos;)", new):
                print("BAD CHARS", tag); errors += 1; continue
            rx = re.compile(r"(<%s>)(.*?)(</%s>)" % (re.escape(tag), re.escape(tag)), re.S)
            ms = list(rx.finditer(text))
            if len(ms) != 1:
                print("COUNT", len(ms), os.path.basename(f), tag); errors += 1; continue
            m = ms[0]
            if m.group(2) == new:
                skipped_same += 1; continue
            text = text[:m.start()] + m.group(1) + new + m.group(3) + text[m.end():]
            changed += 1
        if APPLY and errors == 0:
            ET.fromstring(text.encode("utf-8"))
            data = text.encode("utf-8")
            if bom:
                data = b"\xef\xbb\xbf" + data
            open(path, "wb").write(data)
    print("changed:", changed, "already same:", skipped_same, "errors:", errors, "files:", len(by_file), "APPLY" if APPLY else "DRY")


if __name__ == "__main__":
    main()
