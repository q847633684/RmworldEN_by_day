"""
将提取结果合并进 rjw-zh 汉化包：保留已有中文，补全新 key。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

# packageId -> rjw-zh 相对内容根（位于汉化包内）
PACKAGE_TO_ZH_FOLDER = {
    "rim.job.world": "1.6/RJW",
    "ed86.rjw.whorebeds": "1.6/rjw-whorebeds",
    "nugerumon.romancetweaksmoreoptions": "1.6/romance-tweaks-more-options",
    "vegapnk.cumpilation": "1.6/Cumpilation",
    "eltoro.stretching": "1.6/rjw-elt-stretching",
    "dord.nuditymattersmore": "1.6/nudity-matters-more",
    "rjw.fb": "1.6/rjw-fb",
    "rjw.fc": "1.6/rjw-fc",
    "ed86.rjwinsects": "1.6/rjw-insects",
    "rjw.std": "1.6/rjw-std",
    "c0ffee.rimworld.animations": "1.6/Rimworld-Animations",
    "rjw.quirks": "1.6/rjw-quirks",
    "c0ffee.rjw.events": "1.6/rjw-events",
    "otyoty.sizedapparel": "1.6/sized-apparel-zero",
    "otyoty.sizedapparel.extended": "1.6/sized-apparel-extended",
    "abscon.privacy.please": "1.6/privacy-please",
    "rimworld.ekss.rjwex": "1.6/rjw-ex",
    "vegapnk.rjw.genes": "1.6/rjw-genes",
    "rjw.sexperience": "1.6/rjw-sexperience",
    "rjw.sexperience.ideology": "1.6/rjw-sexperience-ideology",
    "rjw.menstruation": "1.6/rjw-menstruation",
    "hehehew.sizedapparelforslaves": "1.6/sized-apparel-for-slaves",
    "teacher.uap": "1.6/uap",
    "rim.job.world.pe": "1.6/RJWPE",
    "moth.rjw.flavor": "1.6/rjw-flavor-text",
    "archersaiter.rjw.traits": "1.6/rjw-traits",
    "asmr.rjw.racesupport": "1.6/rjw-race-support",  # 保留 1.6 Content / Mods 相对路径
    # 启用列表中有、旧包可能没有的新模组
    "eltoro.sexreaction": "1.6/rjw-sexreaction",
    "eltoro.sexreaction.si": "1.6/rjw-sexreaction-si",
    "euclidean.rjw.patches": "1.6/rjw-euclidean-patches",
    "rjw.lifeanddeath.animations": "1.6/rjw-lifeanddeath-animations",
    "tiantian.milkcum": "1.6/milkcum",
    "eltoro.rjw.menstruation.resources": "1.6/rjw-menstruation-resources",
    "eltoro.rjw.menstruation.fluids": "1.6/rjw-menstruation-fluids",
    "akaster.equalmilking": "1.6/equalmilking",
    "rjw.gonadzreloaded": "1.6/rjw-gonadzreloaded",
    "rjw.parasite": "1.6/rjw-parasite",
}


def _local(tag: str) -> str:
    if tag and "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return tag or ""


def parse_language_xml(path: Path) -> Dict[str, Tuple[str, Optional[str]]]:
    """返回 key -> (text, en_comment)。"""
    out: Dict[str, Tuple[str, Optional[str]]] = {}
    try:
        tree = ET.parse(path)
    except ET.ParseError:
        return out
    root = tree.getroot()
    pending_en: Optional[str] = None
    for node in list(root):
        if isinstance(node.tag, str) and node.tag is ET.Comment or str(type(node)).endswith("Comment'>"):
            # ElementTree Comment handling
            pass
        if node.tag is ET.Comment or _local(str(node.tag)) == "Comment":
            text = (node.text or "").strip()
            if text.startswith("EN:"):
                pending_en = text[3:].strip()
            continue
        # Comment nodes in ElementTree are not normal Elements with .tag string sometimes
        if not isinstance(node.tag, str):
            text = (getattr(node, "text", None) or "").strip()
            if text.startswith("EN:"):
                pending_en = text[3:].strip()
            continue
        key = _local(node.tag)
        if key in ("", "LanguageData"):
            continue
        val = "".join(node.itertext()) if list(node) else (node.text or "")
        out[key] = (val, pending_en)
        pending_en = None
    return out


def parse_language_xml_robust(path: Path) -> Dict[str, Tuple[str, Optional[str]]]:
    """更稳健：按文本扫描 EN 注释 + 元素。"""
    raw = path.read_text(encoding="utf-8", errors="ignore")
    # 去掉声明后解析，同时用正则收集 EN 注释与紧随 key
    out: Dict[str, Tuple[str, Optional[str]]] = {}
    try:
        # 先用 ET 拿值
        tree = ET.parse(path)
        root = tree.getroot()
    except ET.ParseError:
        return out

    # 用正则按文档顺序取 EN 注释
    en_comments = []
    for m in re.finditer(r"<!--\s*EN:\s*(.*?)\s*-->", raw, flags=re.S):
        en_comments.append(re.sub(r"\s+", " ", m.group(1)).strip())

    # 再按顺序遍历元素，给每个可翻译节点挂注释（尽力）
    idx = 0
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        key = _local(node.tag)
        if key in ("", "LanguageData") or node is root:
            continue
        # 跳过嵌套过深的容器：只要有直接文本或 li 子节点
        has_li = any(_local(c.tag) == "li" for c in list(node) if isinstance(c.tag, str))
        if list(node) and not has_li and (node.text or "").strip() == "":
            continue
        if has_li:
            # 列表型：整段序列化为多个 key.li 不在此扁平合并；保留原文件级合并策略
            continue
        text = (node.text or "").strip()
        en = en_comments[idx] if idx < len(en_comments) else None
        # 仅对叶子字段（无子元素）建立索引
        if not list(node):
            out[key] = (text, en)
            idx += 1
    return out


def looks_translated(text: str, en: Optional[str]) -> bool:
    if not text or not text.strip():
        return False
    if en and text.strip() == en.strip():
        return False
    # 含有较多 CJK 认为已译
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    return cjk > 0


def iter_lang_files(root: Path) -> Iterable[Path]:
    for p in root.rglob("*.xml"):
        parts = {x.lower() for x in p.parts}
        if "chinesesimplified" in parts and ("keyed" in parts or "definjected" in parts):
            yield p


def rel_under_language(path: Path) -> Optional[str]:
    parts = list(path.parts)
    for i, part in enumerate(parts):
        if part.lower() == "chinesesimplified" and i + 1 < len(parts):
            return "/".join(parts[i + 1 :])
    return None


_VERSION_DIR = re.compile(r"^\d+\.\d+$")


def _normalize_content_prefix(parts_before_lang: List[str]) -> Path:
    """
    保留多内容根前缀（1.6 Content、Mods/Revia、Base、Common…），
    剥掉路径中单纯的版本号目录（1.5/1.6/1.7），因汉化包 LoadFolders 已指向版本槽。
    """
    parts = [p for p in parts_before_lang if not _VERSION_DIR.match(p)]
    return Path(*parts) if parts else Path()


def dest_lang_path(extract_mod_dir: Path, src: Path, zh_folder: Path) -> Optional[Path]:
    """
    保留提取目录中 Languages 之前的有意义相对前缀，
    避免 Race Support / Cumpilation 等多内容根被拍平成单一 Languages。
    """
    try:
        rel = src.relative_to(extract_mod_dir)
    except ValueError:
        return None
    parts = list(rel.parts)
    lang_idx = next((i for i, p in enumerate(parts) if p.lower() == "languages"), None)
    if lang_idx is None:
        return None
    prefix = _normalize_content_prefix(parts[:lang_idx])
    after = rel_under_language(src)
    if not after:
        return None
    return zh_folder / prefix / "Languages" / "ChineseSimplified" / Path(after)


def _xml_escape(text: str) -> str:
    return (
        (text or "")
        .replace("--", "—")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _append_missing_flat_keys(
    dst: Path, missing: Dict[str, Tuple[str, Optional[str]]]
) -> int:
    """在已有 LanguageData 文件末尾补缺扁平 key，避免同名路径覆盖丢译。"""
    if not missing:
        return 0
    text = dst.read_text(encoding="utf-8", errors="ignore")
    marker = "</LanguageData>"
    if marker not in text:
        return 0
    lines: List[str] = []
    for key, (val, en) in sorted(missing.items()):
        en_show = en or val
        lines.append(f"  <!--EN: {_xml_escape(en_show)}-->")
        lines.append(f"  <{key}>{_xml_escape(val)}</{key}>")
    block = "\n".join(lines) + "\n"
    dst.write_text(text.replace(marker, block + marker, 1), encoding="utf-8")
    return len(missing)


def _write_flat_language_data(
    dst: Path,
    merged: Dict[str, Tuple[str, Optional[str]]],
) -> None:
    lines = ['<?xml version="1.0" encoding="utf-8"?>', "<LanguageData>"]
    for key, (val, en) in sorted(merged.items()):
        en_show = en or val
        lines.append(f"  <!--EN: {_xml_escape(en_show)}-->")
        lines.append(f"  <{key}>{_xml_escape(val)}</{key}>")
    lines.append("</LanguageData>")
    lines.append("")
    dst.write_text("\n".join(lines), encoding="utf-8")


def merge_file(
    src: Path, dst: Path
) -> Tuple[int, int, int, List[Dict[str, str]]]:
    """
    将 src 模板合并到 dst（同名路径按 key 合并，不整文件覆盖）。
    返回 (kept_zh, filled_new, total_keys_in_result, new_entries)。
    new_entries: [{key, text, en, file}, ...] 本次新写入/补全的 key。
    """
    new_entries: List[Dict[str, str]] = []
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.exists():
        shutil.copy2(src, dst)
        keys = parse_language_xml_robust(src)
        for k, (val, en) in keys.items():
            new_entries.append(
                {
                    "key": k,
                    "text": val or "",
                    "en": en or val or "",
                    "file": str(dst),
                }
            )
        return (0, len(keys), len(keys), new_entries)

    src_map = parse_language_xml_robust(src)
    dst_map = parse_language_xml_robust(dst)
    if not src_map and not dst_map:
        return (0, 0, 0, new_entries)

    dst_text = dst.read_text(encoding="utf-8", errors="ignore")
    src_text = src.read_text(encoding="utf-8", errors="ignore")
    dst_cjk = sum(1 for ch in dst_text if "\u4e00" <= ch <= "\u9fff")
    complex_xml = "<li>" in src_text or "<li>" in dst_text

    # 含 <li> 的复杂结构：保留原文件，只补 dst 缺少的扁平 key
    if complex_xml and dst_cjk >= 3:
        missing = {k: v for k, v in src_map.items() if k not in dst_map}
        filled = _append_missing_flat_keys(dst, missing)
        for k, (val, en) in missing.items():
            new_entries.append(
                {
                    "key": k,
                    "text": val or "",
                    "en": en or val or "",
                    "file": str(dst),
                }
            )
        return (len(dst_map), filled, len(dst_map) + filled, new_entries)

    if complex_xml and dst_cjk < 3:
        shutil.copy2(src, dst)
        for k, (val, en) in src_map.items():
            new_entries.append(
                {
                    "key": k,
                    "text": val or "",
                    "en": en or val or "",
                    "file": str(dst),
                }
            )
        return (0, len(src_map), len(src_map), new_entries)

    # 扁平合并：并集，已有中文优先，避免同名文件互相覆盖丢 key
    kept = 0
    filled = 0
    merged: Dict[str, Tuple[str, Optional[str]]] = {}
    for key in set(src_map) | set(dst_map):
        src_val, src_en = src_map.get(key, ("", None))
        dst_val, dst_en = dst_map.get(key, ("", None))
        if key in dst_map and looks_translated(dst_val, dst_en or src_en):
            merged[key] = (dst_val, dst_en or src_en)
            kept += 1
        elif key in src_map:
            merged[key] = (src_val, src_en)
            filled += 1
            if key not in dst_map or not looks_translated(dst_val, dst_en or src_en):
                new_entries.append(
                    {
                        "key": key,
                        "text": src_val or "",
                        "en": src_en or src_val or "",
                        "file": str(dst),
                    }
                )
        else:
            merged[key] = (dst_val, dst_en)
            kept += 1

    _write_flat_language_data(dst, merged)
    return (kept, filled, len(merged), new_entries)


def sync_mod(extract_mod_dir: Path, zh_folder: Path) -> Dict[str, object]:
    stats: Dict[str, object] = {
        "files": 0,
        "kept": 0,
        "filled": 0,
        "keys": 0,
        "new_entries": [],
    }
    lang_files = list(iter_lang_files(extract_mod_dir))
    for src in lang_files:
        dst = dest_lang_path(extract_mod_dir, src, zh_folder)
        if not dst:
            continue
        kept, filled, total, new_entries = merge_file(src, dst)
        stats["files"] = int(stats["files"]) + 1
        stats["kept"] = int(stats["kept"]) + kept
        stats["filled"] = int(stats["filled"]) + filled
        stats["keys"] = int(stats["keys"]) + total
        stats["new_entries"] = list(stats["new_entries"]) + new_entries  # type: ignore
    return stats


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--extract-root", required=True)
    ap.add_argument("--zh-root", required=True)
    ap.add_argument("--manifest", help="extract_manifest.json；没有则扫描 extract-root 子目录名=packageId")
    args = ap.parse_args(argv)

    extract_root = Path(args.extract_root)
    zh_root = Path(args.zh_root)
    mods: List[Tuple[str, Path]] = []
    if args.manifest and Path(args.manifest).is_file():
        data = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        for item in data.get("mods", []):
            pkg = item["packageId"]
            # 输出目录按 sanitize 后的模组名
            candidates = [
                extract_root / item.get("safeName", ""),
                extract_root / item.get("name", ""),
                extract_root / pkg,
            ]
            found = next((c for c in candidates if c and Path(c).is_dir()), None)
            if found:
                mods.append((pkg, Path(found)))
    else:
        for child in extract_root.iterdir():
            if child.is_dir():
                mods.append((child.name, child))

    report = []
    for pkg, src_dir in mods:
        folder = PACKAGE_TO_ZH_FOLDER.get(pkg.lower()) or PACKAGE_TO_ZH_FOLDER.get(pkg)
        if not folder:
            # 尝试用目录名当 packageId
            folder = PACKAGE_TO_ZH_FOLDER.get(src_dir.name.lower())
        if not folder:
            report.append({"packageId": pkg, "status": "skip_unmapped", "path": str(src_dir)})
            continue
        dest = zh_root / folder.replace("/", "\\")
        dest.mkdir(parents=True, exist_ok=True)
        stats = sync_mod(src_dir, dest)
        new_entries = list(stats.pop("new_entries", []))
        report.append(
            {
                "packageId": pkg,
                "status": "ok",
                "zh_folder": folder,
                **stats,
                "new_count": len(new_entries),
                "new_entries": new_entries,
            }
        )
        print(
            f"[OK] {pkg} -> {folder} files={stats['files']} "
            f"kept={stats['kept']} filled={stats['filled']} new={len(new_entries)}"
        )

    out_report = zh_root / "_sync_report.json"
    out_report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    # 另存一份「仅新增」摘要，方便查看
    new_only = []
    for item in report:
        if item.get("status") != "ok":
            continue
        for e in item.get("new_entries") or []:
            new_only.append(
                {
                    "packageId": item["packageId"],
                    "zh_folder": item.get("zh_folder"),
                    **e,
                }
            )
    new_path = zh_root / "_sync_new_keys.json"
    new_path.write_text(
        json.dumps(new_only, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Report: {out_report}")
    print(f"New keys: {len(new_only)} -> {new_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
