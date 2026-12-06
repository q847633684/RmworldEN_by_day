"""从 git HEAD 恢复本次提取误删/英文化的中文，并迁入正确 Class 目录。"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from extract.utils.language_xml_io import parse_language_xml_entries, write_language_data
from extract.workflow.rel_path_converter import normalize_definjected_rel_folder

ZH = Path(r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\rjw-zh")
CJK = re.compile(r"[\u4e00-\u9fff]")

# flavor-text 已正确迁到 RulePackDef flat_with_li
SKIP_PREFIXES = (
    "1.6/rjw-flavor-text/Languages/ChineseSimplified/DefInjected/RulePackDefs/",
)


def _git(*args: str) -> str:
    return subprocess.check_output(
        ["git", *args], cwd=ZH, text=True, encoding="utf-8", errors="replace"
    )


def _looks_zh(text: str) -> bool:
    return bool(text and CJK.search(text))


def _entries_from_text(xml_text: str) -> dict:
    tmp = ZH / "_recover_tmp.xml"
    tmp.write_text(xml_text, encoding="utf-8")
    try:
        return parse_language_xml_entries(tmp)
    finally:
        tmp.unlink(missing_ok=True)


def _merge_zh_into(dst: Path, donor_text: str) -> int:
    """把 donor 中文 key 写入 dst；已有中文不覆盖。返回写入条数。"""
    donor = _entries_from_text(donor_text)
    base = parse_language_xml_entries(dst) if dst.is_file() else {}
    filled = 0
    for k, (v, en) in donor.items():
        if not _looks_zh(v):
            continue
        old = base.get(k)
        if old and _looks_zh(old[0]):
            continue
        base[k] = (v, en)
        filled += 1
    if filled or not dst.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        write_language_data(dst, base)
    return filled


def _definjected_target(rel: str) -> Path:
    """DefInjected 下路径：复数目录归一到 Class 名。"""
    parts = Path(rel).parts
    if "DefInjected" not in parts:
        return ZH / rel
    idx = parts.index("DefInjected")
    di_rel = "/".join(parts[idx + 1 :])
    norm = normalize_definjected_rel_folder(di_rel)
    return ZH.joinpath(*parts[: idx + 1]) / Path(norm)


def main() -> int:
    status = _git("status", "--porcelain")
    deleted = []
    for line in status.splitlines():
        code, path = line[:2], line[3:].strip().strip('"')
        if path.endswith(".xml") and (code.strip() == "D" or code == " D"):
            deleted.append(path)

    restored = 0
    filled = 0

    for f in deleted:
        if any(f.startswith(p) for p in SKIP_PREFIXES):
            continue
        old = _git("show", f"HEAD:{f}")
        target = _definjected_target(f)

        if not _looks_zh(old):
            # Cumpilation 无中文的聚合文件也恢复，避免目录被 stub 掏空
            if "/Cumpilation/" in f.replace("\\", "/") and not target.is_file():
                target = ZH / f
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(old, encoding="utf-8")
                restored += 1
            continue

        if target.is_file():
            n = _merge_zh_into(target, old)
            filled += n
            if n:
                restored += 1
        else:
            entries = _entries_from_text(old)
            target.parent.mkdir(parents=True, exist_ok=True)
            write_language_data(target, entries)
            restored += 1
            filled += sum(1 for _, (v, _) in entries.items() if _looks_zh(v))

    # RapeEnemy：旧 Jobs_Bestiality → Jobs_Rape
    rape = ZH / "1.6/RJW/Languages/ChineseSimplified/DefInjected/JobDef/Jobs_Rape.xml"
    old_best = _git(
        "show",
        "HEAD:1.6/RJW/Languages/ChineseSimplified/DefInjected/JobDef/Jobs_Bestiality.xml",
    )
    filled += _merge_zh_into(rape, old_best)

    # VSIE：恢复那条已译 rulesString
    vsie = ZH / (
        "1.6/rjw-sexperience/Languages/ChineseSimplified/DefInjected/"
        "RulePackDef/RulePacks_VSIE.xml"
    )
    old_vsie = _git(
        "show",
        "HEAD:1.6/rjw-sexperience/Languages/ChineseSimplified/DefInjected/"
        "RulePackDef/RulePacks_VSIE.xml",
    )
    m = re.search(
        r"<li>commentedabout-(?:&gt;|->)([^<]+)</li>",
        old_vsie,
    )
    if m and vsie.is_file() and _looks_zh(m.group(1)):
        text = vsie.read_text(encoding="utf-8")
        new_text, c = re.subn(
            r"(<li>commentedabout-&gt;)told a joke about(</li>)",
            rf"\g<1>{m.group(1)}\2",
            text,
            count=1,
        )
        if c:
            vsie.write_text(new_text, encoding="utf-8")
            filled += 1

    tips = ZH / "1.6/RJW/Languages/ChineseSimplified/DefInjected/TipSetDef/Tips.xml"
    if not tips.is_file():
        tips.parent.mkdir(parents=True, exist_ok=True)
        tips.write_text(
            _git(
                "show",
                "HEAD:1.6/RJW/Languages/ChineseSimplified/DefInjected/TipSetDef/Tips.xml",
            ),
            encoding="utf-8",
        )
        restored += 1

    print(f"restored_files={restored} filled_keys={filled}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
