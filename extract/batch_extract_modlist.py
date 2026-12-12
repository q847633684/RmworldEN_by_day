"""
按 RimSort / ModsConfig 启用列表批量提取翻译模板。

用法:
  python -m extract.batch_extract_modlist ^
    --modlist "C:\\Users\\...\\RimSort\\modlists\\1.7.xml" ^
    --output "D:\\extract_out" ^
    --version 1.7 ^
    --filter-regex "rjw|rim\\.job\\.world|nuditymatters|cumpilation|..."
"""

from __future__ import annotations

import argparse
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from utils.rimworld_about import (
    get_mod_name_from_about,
    get_package_id_from_about,
    sanitize_mod_name_for_path,
)
from utils.ui_style import ui

DEFAULT_MOD_ROOTS = [
    r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods",
    r"C:\Program Files (x86)\Steam\steamapps\workshop\content\294100",
]

DEFAULT_RJW_FILTER = (
    r"rjw|rim\.job\.world|nuditymatters|cumpilation|sizedapparel|"
    r"privacy\.please|whorebeds|romancetweak|stretching|sexreaction|"
    r"onahole|brothel|animations|uap|flavor|gonadz|parasite|milkcum|"
    r"equalmilking|menstruation"
)

SKIP_PACKAGE_IDS = {
    "rjw.zh.dd",
    "ludeon.rimworld",
    "ludeon.rimworld.royalty",
    "ludeon.rimworld.ideology",
    "ludeon.rimworld.biotech",
    "ludeon.rimworld.anomaly",
    "ludeon.rimworld.odyssey",
    "brrainz.harmony",
}


def parse_active_package_ids(modlist_path: str) -> List[str]:
    tree = ET.parse(modlist_path)
    root = tree.getroot()
    active = root.find("activeMods")
    if active is None:
        return []
    return [
        (li.text or "").strip()
        for li in active.findall("li")
        if (li.text or "").strip()
    ]


def build_package_index(mod_roots: Sequence[str]) -> Dict[str, str]:
    index: Dict[str, str] = {}
    for root in mod_roots:
        base = Path(root)
        if not base.is_dir():
            continue
        for child in base.iterdir():
            if not child.is_dir():
                continue
            pkg = get_package_id_from_about(str(child))
            if pkg:
                index[pkg.lower()] = str(child.resolve())
    return index


def filter_package_ids(
    package_ids: Iterable[str], filter_regex: Optional[str]
) -> List[str]:
    pattern = re.compile(filter_regex, re.I) if filter_regex else None
    out: List[str] = []
    for pkg in package_ids:
        low = pkg.lower()
        if low in SKIP_PACKAGE_IDS:
            continue
        if pattern and not pattern.search(low):
            continue
        out.append(pkg)
    return out


def resolve_mods(
    package_ids: Sequence[str], index: Dict[str, str]
) -> Tuple[List[Tuple[str, str, str]], List[str]]:
    resolved: List[Tuple[str, str, str]] = []
    missing: List[str] = []
    for pkg in package_ids:
        path = index.get(pkg.lower())
        if not path:
            missing.append(pkg)
            continue
        name = get_mod_name_from_about(path) or pkg
        resolved.append((pkg, path, name))
    return resolved, missing


def extract_from_modlist(
    modlist: str,
    output: str,
    version: str,
    filter_regex: Optional[str],
    mod_roots: Sequence[str],
) -> Dict[str, object]:
    """按启用列表顺序提取，最后写 extract_manifest.json（只列成功的模组，safeName 为实际输出目录名）。"""
    package_ids = filter_package_ids(parse_active_package_ids(modlist), filter_regex)
    index = build_package_index(mod_roots)
    resolved, missing = resolve_mods(package_ids, index)

    ui.print_section_header("按启用列表批量提取", ui.Icons.BATCH)
    ui.print_info(f"模组列表: {modlist}")
    ui.print_info(f"版本: {version}")
    ui.print_info(f"输出: {output}")
    ui.print_success(f"待提取 {len(resolved)} 个模组")
    for pkg, _path, name in resolved:
        ui.print_info(f"  · {name} ({pkg})")
    if missing:
        ui.print_warning(f"未找到本地目录 {len(missing)} 个:")
        for pkg in missing:
            ui.print_warning(f"  · {pkg}")

    out_base = Path(output)
    out_base.mkdir(parents=True, exist_ok=True)

    from extract.workflow.handler import handle_extract

    extracted: List[Dict[str, str]] = []
    failed: List[Dict[str, str]] = []
    seen_safe: Dict[str, str] = {}
    for pkg, path, name in resolved:
        safe = sanitize_mod_name_for_path(name) or sanitize_mod_name_for_path(pkg)
        if safe in seen_safe:
            ui.print_warning(
                f"输出目录名冲突: '{safe}' ← [{seen_safe[safe]}] 与 [{name}]"
            )
            safe = f"{safe}__{sanitize_mod_name_for_path(pkg) or pkg}"
            ui.print_info(f"  已改用: {safe}")
        seen_safe[safe] = name
        out_dir = str(out_base / safe)
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        ui.print_header(f"提取: {name}")
        try:
            ret = handle_extract(
                batch_mod_dir=path,
                batch_output_dir=out_dir,
                batch_version=version,
            )
            error = None if ret is not None else "无提取结果"
        except Exception as exc:  # pylint: disable=broad-except
            error = str(exc)
        if error:
            failed.append({"packageId": pkg, "name": name, "error": error})
            ui.print_warning(f"失败: {name}: {error}")
        else:
            extracted.append({"packageId": pkg, "path": path, "name": name, "safeName": safe})
            ui.print_success(f"完成: {name} → {out_dir}")

    manifest_path = out_base / "extract_manifest.json"
    manifest_path.write_text(
        json.dumps(
            {"modlist": modlist, "version": version, "mods": extracted,
             "missing": missing, "failed": failed},
            ensure_ascii=False, indent=2,
        ),
        encoding="utf-8",
    )
    ui.print_success(f"完成: 成功 {len(extracted)}，失败/空 {len(failed)}")
    return {
        "output": str(out_base),
        "manifest_path": str(manifest_path),
        "success": len(extracted),
        "mods": extracted,
        "failed": failed,
        "missing": missing,
    }


def run_batch(
    modlist: str,
    output: str,
    version: str,
    filter_regex: Optional[str],
    mod_roots: Sequence[str],
    workers: int = 1,
) -> int:
    result = extract_from_modlist(modlist, output, version, filter_regex, mod_roots)
    return 0 if not result["failed"] else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="按启用列表批量提取 RimWorld 翻译")
    parser.add_argument("--modlist", required=True, help="RimSort/ModsConfig XML 路径")
    parser.add_argument("--output", required=True, help="提取输出根目录")
    parser.add_argument("--version", default="1.7", help="优先提取的游戏版本")
    parser.add_argument(
        "--filter-regex",
        default=DEFAULT_RJW_FILTER,
        help="只提取 packageId 匹配的模组；空字符串表示不过滤",
    )
    parser.add_argument(
        "--mod-root",
        action="append",
        default=[],
        help="本地 Mods/Workshop 根目录，可重复；默认 Steam Mods+Workshop",
    )
    parser.add_argument("--workers", type=int, default=1, help="预留并行参数（当前顺序执行）")
    args = parser.parse_args(argv)
    roots = args.mod_root or DEFAULT_MOD_ROOTS
    filt = args.filter_regex if args.filter_regex != "" else None
    return run_batch(
        modlist=args.modlist,
        output=args.output,
        version=args.version,
        filter_regex=filt,
        mod_roots=roots,
        workers=args.workers,
    )


if __name__ == "__main__":
    raise SystemExit(main())
