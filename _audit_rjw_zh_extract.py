"""审阅 rjw-zh 提取结果：CJK 丢失、格式、相对英文源的覆盖率。"""
from __future__ import annotations

import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path

from extract.utils.language_xml_io import parse_language_xml_entries, split_list_key
from extract.workflow.rel_path_converter import normalize_definjected_type_folder

ZH = Path(r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\rjw-zh")
ENABLED = Path(r"C:\Users\21061\Desktop\RmworldEN_by_day\_enabled_rjw_mods.json")
CJK = re.compile(r"[\u4e00-\u9fff]")

from extract.sync_to_zh_pack import PACKAGE_TO_ZH_FOLDER


def git(*args: str) -> str:
    return subprocess.check_output(
        ["git", *args], cwd=ZH, text=True, encoding="utf-8", errors="replace"
    )


def looks_zh(t: str) -> bool:
    return bool(t and CJK.search(t))


def main() -> int:
    print("=== 1) modified wipe/drop vs HEAD ===")
    st = git("status", "--porcelain")
    bad_mod = []
    ok_mod = 0
    for line in st.splitlines():
        code, path = line[:2], line[3:].strip().strip('"')
        if "M" not in code or not path.endswith(".xml"):
            continue
        p = ZH / path
        if not p.is_file():
            continue
        try:
            old = git("show", f"HEAD:{path}")
        except subprocess.CalledProcessError:
            continue
        new = p.read_text(encoding="utf-8", errors="replace")
        oc, nc = len(CJK.findall(old)), len(CJK.findall(new))
        if oc > 0 and nc == 0:
            bad_mod.append((path, oc, nc, "WIPED"))
        elif oc > 20 and nc < oc * 0.5:
            bad_mod.append((path, oc, nc, "DROP"))
        else:
            ok_mod += 1
    print(f"modified_ok={ok_mod} bad={len(bad_mod)}")
    for row in bad_mod[:30]:
        print(" ", row)

    print("\n=== 2) deleted files that still had CJK and not migrated ===")
    deleted = []
    for line in st.splitlines():
        code, path = line[:2], line[3:].strip().strip('"')
        if path.endswith(".xml") and (code.strip() == "D" or code == " D"):
            deleted.append(path)
    lost = []
    migrated = 0
    for f in deleted:
        try:
            old = git("show", f"HEAD:{f}")
        except subprocess.CalledProcessError:
            continue
        if not looks_zh(old):
            continue
        snippets = [m.group(0) for m in re.finditer(r"[\u4e00-\u9fff]{3,}", old)][:4]
        if not snippets:
            continue
        # search under same ChineseSimplified
        parts = Path(f).parts
        if "ChineseSimplified" not in parts:
            lost.append((f, "no_lang"))
            continue
        idx = parts.index("ChineseSimplified")
        lang = ZH.joinpath(*parts[: idx + 1])
        found = False
        for p in lang.rglob("*.xml"):
            try:
                t = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if any(s in t for s in snippets):
                found = True
                break
        if found:
            migrated += 1
        else:
            lost.append((f, len(CJK.findall(old))))
    print(f"deleted_with_cjk_migrated={migrated} lost={len(lost)}")
    for row in lost[:25]:
        print(" ", row)

    print("\n=== 3) format checks on changed/new xml under 1.6 ===")
    fmt_issues = []
    bare_li = 0
    plural_folder = 0
    empty_files = 0
    sample_files = 0
    for line in st.splitlines():
        code, path = line[:2], line[3:].strip().strip('"')
        if not path.endswith(".xml"):
            continue
        if code.startswith("?"):
            p = ZH / path
        elif "M" in code or code.startswith("A"):
            p = ZH / path
        else:
            continue
        if not p.is_file():
            continue
        sample_files += 1
        text = p.read_text(encoding="utf-8", errors="replace")
        if "<LanguageData" not in text and "<Defs" not in text:
            # LoadFolders etc ok
            continue
        if "<LanguageData" not in text:
            continue
        if re.search(r"<LanguageData[^>]*>\s*<li>", text):
            bare_li += 1
            fmt_issues.append((path, "bare_root_li"))
        # plural DefInjected folder
        if "DefInjected" in p.parts:
            i = p.parts.index("DefInjected")
            if i + 1 < len(p.parts):
                folder = p.parts[i + 1]
                norm = normalize_definjected_type_folder(folder)
                if norm != folder and folder.endswith("Defs"):
                    plural_folder += 1
                    fmt_issues.append((path, f"plural_folder={folder}"))
        entries = parse_language_xml_entries(p)
        if not entries and "LanguageData" in text:
            # maybe only empty
            if not re.search(r"<[A-Za-z]", text.split("LanguageData", 1)[-1][:200]):
                empty_files += 1
        # list keys should preferably be writable as flat_with_li; indexed .N still ok
        indexed = sum(1 for k in entries if split_list_key(k))
        # check malformed key=li
        if any(k == "li" for k in entries):
            fmt_issues.append((path, "key_equals_li"))
    print(
        f"sampled={sample_files} bare_li={bare_li} plural_folder={plural_folder} "
        f"empty={empty_files} fmt_issues={len(fmt_issues)}"
    )
    for row in fmt_issues[:40]:
        print(" ", row)

    print("\n=== 4) coverage: EN defs keys vs ZH for sample mods ===")
    mods = json.loads(ENABLED.read_text(encoding="utf-8"))
    # spot-check a few important ones with TemplateManager extract
    from extract.workflow.manager import TemplateManager

    tm = TemplateManager()
    samples = [
        ("rim.job.world", r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\RJW"),
        ("ed86.rjw.whorebeds", r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\rjw-whorebeds"),
        ("asmr.rjw.racesupport", r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\rjw-race-support"),
        ("teacher.uap", r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\uap"),
        ("vegapnk.cumpilation", None),  # stub diverted
    ]
    for pkg, path in samples:
        item = next((m for m in mods if m["PackageId"] == pkg), None)
        if not item:
            print(f" skip {pkg}")
            continue
        mod_path = item["Path"]
        rel = PACKAGE_TO_ZH_FOLDER.get(pkg)
        path_l = mod_path.lower().replace("\\", "/")
        name_l = (item.get("Name") or "").lower()
        is_stub = ("stub" in path_l) or ("stub" in name_l)
        if is_stub and rel in ("1.6/Cumpilation", "1.6/equalmilking"):
            print(f" {pkg}: STUB diverted (ok)")
            continue
        if not rel:
            print(f" {pkg}: no map")
            continue
        zh_out = ZH / rel
        # find content roots roughly: prefer 1.6
        roots = []
        lf = Path(mod_path) / "LoadFolders.xml"
        if (Path(mod_path) / "1.6").is_dir():
            roots.append(str(Path(mod_path) / "1.6"))
        elif Path(mod_path).is_dir():
            roots.append(mod_path)
        if not roots:
            print(f" {pkg}: no root")
            continue
        root = roots[0]
        # For race-support use 1.6 Content under loadfolders - simplify: use first existing Defs
        if pkg == "asmr.rjw.racesupport":
            cand = Path(mod_path) / "1.6 Content"
            if cand.is_dir():
                root = str(cand)
            zh_lang = zh_out / "1.6 Content"
        else:
            zh_lang = zh_out

        try:
            _k, defs = tm.extract_all_translations(
                root,
                "English",
                data_source_choice="defs_only",
                has_input_keyed=False,
            )
        except Exception as exc:  # noqa: BLE001
            print(f" {pkg}: extract fail {exc}")
            continue
        en_keys = {x[0].split("/", 1)[-1] if "/" in x[0] else x[0] for x in defs}
        # load all zh DI keys
        zh_keys = set()
        zh_zh = 0
        zh_en_only = 0
        di = None
        for p in Path(zh_lang).rglob("DefInjected"):
            if "ChineseSimplified" in p.parts:
                di = p
                break
        if di and di.is_dir():
            for xml in di.rglob("*.xml"):
                entries = parse_language_xml_entries(xml)
                for k, (v, _) in entries.items():
                    zh_keys.add(k)
                    if looks_zh(v):
                        zh_zh += 1
                    else:
                        zh_en_only += 1
        missing = en_keys - zh_keys
        print(
            f" {pkg}: en_keys={len(en_keys)} zh_keys={len(zh_keys)} "
            f"missing={len(missing)} zh_translated={zh_zh} en_body={zh_en_only}"
        )
        if missing and len(missing) <= 15:
            print("   missing sample:", sorted(missing)[:15])
        elif missing:
            print("   missing sample:", sorted(missing)[:10])

    print("\n=== 5) spot files ===")
    spots = [
        "1.6/RJW/Languages/ChineseSimplified/DefInjected/TipSetDef/Tips.xml",
        "1.6/RJW/Languages/ChineseSimplified/DefInjected/JobDef_RapeEnemy/Jobs_Rape.xml",
        "1.6/rjw-whorebeds/Languages/ChineseSimplified/DefInjected/ThingDef/Items_WhoreBeds.xml",
        "1.6/rjw-race-support/1.6 Content/Languages/ChineseSimplified/DefInjected/HediffDef/Hediffs_Dud.xml",
        "1.6/rjw-sexperience/Languages/ChineseSimplified/DefInjected/RulePackDef/RulePacks_VSIE.xml",
        "1.6/uap/Languages/ChineseSimplified/DefInjected/InteractionDef/Sex_Scissoring.xml",
        "1.6/Cumpilation/Languages/ChineseSimplified/DefInjected/HediffDef/HediffDef.xml",
        "1.6/RJW/Languages/ChineseSimplified/Keyed/RimJobWorldKeys.xml",
    ]
    for f in spots:
        p = ZH / f
        if not p.exists():
            print(f" MISSING {f}")
            continue
        t = p.read_text(encoding="utf-8", errors="replace")
        entries = parse_language_xml_entries(p)
        li_containers = len(re.findall(r"<[^/>]+\.rulesStrings>|<[^/>]+\.tips>", t))
        print(
            f" {Path(f).name}: cjk={len(CJK.findall(t))} keys={len(entries)} "
            f"bare_li={bool(re.search(r'<LanguageData[^>]*>\\s*<li>', t))} "
            f"has_list_container={li_containers>0 or any(split_list_key(k) for k in entries)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
