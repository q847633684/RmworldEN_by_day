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

from extract.utils.language_xml_io import (
    parse_language_xml_entries,
    write_language_data,
)

# packageId -> rjw-zh 相对内容根（位于汉化包内）。
# 兜底表：优先按包内 LoadFolders.xml 推导（见 resolve_zh_folder），推导不到才用这里。
PACKAGE_TO_ZH_FOLDER = {
    "rim.job.world": "1.6/RJW",
    "ed86.rjw.whorebeds": "1.7/rjw-whorebeds",
    "nugerumon.romancetweaksmoreoptions": "1.6/romance-tweaks-more-options",
    "vegapnk.cumpilation": "1.6/Cumpilation",
    "eltoro.stretching": "1.7/rjw-elt-stretching",
    "dord.nuditymattersmore": "1.7/nudity-matters-more-combined-edition",
    "rjw.fb": "1.6/rjw-fb",
    "rjw.fc": "1.6/rjw-fc",
    "ed86.rjwinsects": "1.6/rjw-insects",
    "rjw.std": "1.6/rjw-std",
    "c0ffee.rimworld.animations": "1.6/Rimworld-Animations",
    "rjw.quirks": "1.6/rjw-quirks",
    "c0ffee.rjw.events": "1.6/rjw-events",
    "otyoty.sizedapparel": "1.7/sized-apparel-zero",
    "otyoty.sizedapparel.extended": "1.6/sized-apparel-extended",
    "abscon.privacy.please": "1.6/privacy-please",
    "rimworld.ekss.rjwex": "1.6/rjw-ex",
    "vegapnk.rjw.genes": "1.7/rjw-genes",
    "rjw.sexperience": "1.6/rjw-sexperience",
    "rjw.sexperience.ideology": "1.6/rjw-sexperience-ideology",
    "rjw.menstruation": "1.6/rjw-menstruation",
    "hehehew.sizedapparelforslaves": "1.7/sized-apparel-for-slaves",
    "teacher.uap": "1.6/uap",
    "rim.job.world.pe": "1.6/RJWPE",
    "moth.rjw.flavor": "1.6/rjw-flavor-text",
    "archersaiter.rjw.traits": "1.7/rjw-traits",
    "asmr.rjw.racesupport": "1.6/rjw-race-support",  # 保留 1.6 Content / Mods 相对路径
    # 启用列表中有、旧包可能没有的新模组
    "eltoro.sexreaction": "1.7/rjw-sexreaction",
    "eltoro.sexreaction.si": "1.7/rjw-sexreaction-si",
    "euclidean.rjw.patches": "1.6/rjw-euclidean-patches",
    "rjw.lifeanddeath.animations": "1.7/rjw-lifeanddeath-animations",
    "tiantian.milkcum": "1.6/milkcum",
    "eltoro.rjw.menstruation.resources": "1.7/rjw-menstruation-resources",
    "eltoro.rjw.menstruation.fluids": "1.7/rjw-menstruation-fluids",
    "akaster.equalmilking": "1.6/equalmilking",
    "rjw.gonadzreloaded": "1.7/rjw-gonadzreloaded",
    "rjw.parasite": "1.7/rjw-parasite",
}

# packageId（小写）-> 目录：仅当 LoadFolders 推导结果不对时才在此显式指定
PACKAGE_FOLDER_OVERRIDES: Dict[str, str] = {}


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
    """解析 LanguageData（含 flat_with_li 的 container.<li> → key.N）。"""
    return parse_language_xml_entries(path)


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


def _append_missing_flat_keys(
    dst: Path, missing: Dict[str, Tuple[str, Optional[str]]]
) -> int:
    """补缺 key：整文件按 flat_with_li 重写，避免列表项被写成裸标签。"""
    if not missing:
        return 0
    current = parse_language_xml_entries(dst)
    current.update(missing)
    write_language_data(dst, current)
    return len(missing)


def _write_flat_language_data(
    dst: Path,
    merged: Dict[str, Tuple[str, Optional[str]]],
) -> None:
    """写回 LanguageData（列表 key 使用容器 + <li>）。"""
    write_language_data(dst, merged)


def resolve_aggregated_definjected_dir(def_type_dir: Path) -> Dict[str, int]:
    """
    同一 DefInjected/<DefType>/ 下若同时存在旧聚合文件 <DefType>.xml
    与按源 Defs basename 拆分的新文件：把聚合文件中的中文迁入新文件后删除聚合文件。
    """
    stats = {"migrated_keys": 0, "updated_files": 0, "deleted_agg": 0}
    if not def_type_dir.is_dir():
        return stats
    def_type = def_type_dir.name
    agg = def_type_dir / f"{def_type}.xml"
    if not agg.is_file():
        return stats
    others = sorted(
        p for p in def_type_dir.glob("*.xml") if p.resolve() != agg.resolve()
    )
    if not others:
        return stats

    agg_map = parse_language_xml_robust(agg)
    if not agg_map:
        return stats

    # key -> 最适合落入的新文件（按该文件已有 key 的重叠优先）
    other_maps = {p: parse_language_xml_robust(p) for p in others}
    key_owner: Dict[str, Path] = {}
    for path, mp in other_maps.items():
        for k in mp:
            # 多个新文件都有同一 key 时保留先到的
            key_owner.setdefault(k, path)

    # 聚合里有、新文件都没有的 key：并入与聚合重叠最多的那个新文件
    overlap_counts = {
        p: sum(1 for k in mp if k in agg_map) for p, mp in other_maps.items()
    }
    default_target = max(others, key=lambda p: (overlap_counts.get(p, 0), -len(p.name)))

    changed_files: Dict[Path, Dict[str, Tuple[str, Optional[str]]]] = {
        p: dict(mp) for p, mp in other_maps.items()
    }

    for key, (agg_val, agg_en) in agg_map.items():
        target = key_owner.get(key, default_target)
        cur_map = changed_files[target]
        cur_val, cur_en = cur_map.get(key, ("", None))
        if key in cur_map and looks_translated(cur_val, cur_en or agg_en):
            continue
        if looks_translated(agg_val, agg_en):
            cur_map[key] = (agg_val, agg_en or cur_en)
            stats["migrated_keys"] += 1
        elif key not in cur_map:
            cur_map[key] = (agg_val, agg_en)
            stats["migrated_keys"] += 1

    for path, mp in changed_files.items():
        if mp != other_maps[path]:
            _write_flat_language_data(path, mp)
            stats["updated_files"] += 1

    try:
        agg.unlink()
        stats["deleted_agg"] = 1
    except OSError:
        pass
    return stats


def resolve_aggregated_definjected_tree(root: Path) -> Dict[str, int]:
    """递归处理 root 下所有 DefInjected/<DefType>/ 的旧聚合文件。"""
    total = {"migrated_keys": 0, "updated_files": 0, "deleted_agg": 0, "dirs": 0}
    if not root.is_dir():
        return total
    for di in root.rglob("DefInjected"):
        if not di.is_dir() or di.name != "DefInjected":
            continue
        for def_type_dir in di.iterdir():
            if not def_type_dir.is_dir():
                continue
            st = resolve_aggregated_definjected_dir(def_type_dir)
            if st["deleted_agg"] or st["migrated_keys"] or st["updated_files"]:
                total["dirs"] += 1
                total["migrated_keys"] += st["migrated_keys"]
                total["updated_files"] += st["updated_files"]
                total["deleted_agg"] += st["deleted_agg"]
    return total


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


def sync_mod(
    extract_mod_dir: Path,
    zh_folder: Path,
    zh_root: Optional[Path] = None,
    loaded_index: Optional[Dict[str, str]] = None,
    collision_lookup: Optional[Dict[Tuple[str, str, str], str]] = None,
) -> Dict[str, object]:
    """
    zh_root + loaded_index：目标落在未加载内容根（如剥掉了版本号段）时改写到 LoadFolders 中的路径。
    zh_root + collision_lookup：按 collision_map.json 把原名改写为包内唯一文件名。
    """
    from batch.pack_layout import map_collision_target, redirect_to_loaded

    stats: Dict[str, object] = {
        "files": 0,
        "kept": 0,
        "filled": 0,
        "keys": 0,
        "new_entries": [],
        "resolved_agg": {},
    }
    lang_files = list(iter_lang_files(extract_mod_dir))
    for src in lang_files:
        dst = dest_lang_path(extract_mod_dir, src, zh_folder)
        if not dst:
            continue
        if zh_root is not None:
            dst = redirect_to_loaded(dst, zh_root, loaded_index or {})
            dst = map_collision_target(dst, zh_root, collision_lookup or {})
        kept, filled, total, new_entries = merge_file(src, dst)
        stats["files"] = int(stats["files"]) + 1
        stats["kept"] = int(stats["kept"]) + kept
        stats["filled"] = int(stats["filled"]) + filled
        stats["keys"] = int(stats["keys"]) + total
        stats["new_entries"] = list(stats["new_entries"]) + new_entries  # type: ignore
    # 旧 DefType.xml 与新 basename 并存时：迁中文并删聚合文件
    stats["resolved_agg"] = resolve_aggregated_definjected_tree(zh_folder)
    return stats


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--extract-root", help="提取输出根目录")
    ap.add_argument("--zh-root", required=True, help="汉化包根目录")
    ap.add_argument("--manifest", help="extract_manifest.json；没有则扫描 extract-root 子目录名=packageId")
    ap.add_argument(
        "--resolve-agg-only",
        action="store_true",
        help="仅清理 DefInjected 下旧 DefType.xml 与新 basename 并存问题，不跑同步",
    )
    args = ap.parse_args(argv)

    zh_root = Path(args.zh_root)
    if args.resolve_agg_only:
        st = resolve_aggregated_definjected_tree(zh_root)
        print(
            f"resolve-agg: dirs={st['dirs']} migrated_keys={st['migrated_keys']} "
            f"updated_files={st['updated_files']} deleted_agg={st['deleted_agg']}"
        )
        return 0

    if not args.extract_root:
        ap.error("--extract-root is required unless --resolve-agg-only")

    run_sync(Path(args.extract_root), zh_root, manifest=args.manifest)
    return 0


def resolve_zh_folder(
    package_id: str, src_dir_name: str, load_folders: Dict[str, list]
) -> Tuple[Optional[str], str]:
    """返回 (汉化包内模组目录, 来源)：override > LoadFolders 推导 > 旧硬编码表。"""
    from batch.pack_layout import derive_zh_folder

    for key in (package_id.lower(), src_dir_name.lower()):
        if key in PACKAGE_FOLDER_OVERRIDES:
            return PACKAGE_FOLDER_OVERRIDES[key], "override"
    if load_folders:
        for key in (package_id, src_dir_name):
            derived = derive_zh_folder(key, load_folders)
            if derived:
                return derived, "load_folders"
    for key in (package_id.lower(), package_id, src_dir_name.lower()):
        if key in PACKAGE_TO_ZH_FOLDER:
            return PACKAGE_TO_ZH_FOLDER[key], "legacy_map"
    return None, "unmapped"


def run_sync(
    extract_root: Path, zh_root: Path, manifest: Optional[str] = None
) -> Dict[str, object]:
    """把提取结果同步进汉化包；目标目录与文件名遵循包内 LoadFolders.xml 与 collision_map.json。"""
    from batch.pack_layout import build_loaded_index, load_collision_lookup, parse_load_folders

    load_folders = parse_load_folders(zh_root)
    loaded_index = build_loaded_index(load_folders)
    collision_lookup = load_collision_lookup(zh_root)

    mods: List[Tuple[str, Path]] = []
    if manifest and Path(manifest).is_file():
        data = json.loads(Path(manifest).read_text(encoding="utf-8"))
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
        folder, folder_source = resolve_zh_folder(pkg, src_dir.name, load_folders)
        if not folder:
            report.append({"packageId": pkg, "status": "skip_unmapped", "path": str(src_dir)})
            continue
        dest = zh_root.joinpath(*folder.split("/"))
        dest.mkdir(parents=True, exist_ok=True)
        stats = sync_mod(
            src_dir, dest, zh_root=zh_root,
            loaded_index=loaded_index, collision_lookup=collision_lookup,
        )
        new_entries = list(stats.pop("new_entries", []))
        resolved = stats.pop("resolved_agg", {})
        report.append(
            {
                "packageId": pkg,
                "status": "ok",
                "zh_folder": folder,
                "folder_source": folder_source,
                **stats,
                "new_count": len(new_entries),
                "new_entries": new_entries,
                "resolved_agg": resolved,
            }
        )
        print(
            f"[OK] {pkg} -> {folder} files={stats['files']} "
            f"kept={stats['kept']} filled={stats['filled']} new={len(new_entries)} "
            f"agg_del={resolved.get('deleted_agg', 0)}"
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
    return {
        "mods": [{k: v for k, v in item.items() if k != "new_entries"} for item in report],
        "report_path": str(out_report),
        "new_keys_path": str(new_path),
        "new_key_count": len(new_only),
    }


if __name__ == "__main__":
    raise SystemExit(main())
