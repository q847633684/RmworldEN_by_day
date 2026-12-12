"""
批量提取 → 同步进 LoadFolders 整合包 → 同名文件改名 → 结构审计。
交互入口 handle_extract_to_pack 与 cli.py extract-to-pack 共用 run_extract_to_pack / finish_pack_sync。
"""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from utils.ui_style import ui

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BACKUP_BASE = PROJECT_ROOT / ".cache" / "pack_backup"
DEFAULT_EXTRACT_BASE = PROJECT_ROOT / ".cache" / "pack_extract"
DEFAULT_MODS_CONFIG = (
    Path.home() / "AppData" / "LocalLow" / "Ludeon Studios"
    / "RimWorld by Ludeon Studios" / "Config" / "ModsConfig.xml"
)
DEFAULT_ZH_PACK = Path(r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\rjw-zh")


def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def backup_pack(zh_root: Path, backup_base: Path = DEFAULT_BACKUP_BASE) -> Path:
    """整包复制到 backup_base/<包名>_<时间戳>，跳过 .git 等目录。"""
    from batch.untranslated import IGNORED_DIRS

    dest = backup_base / f"{zh_root.name}_{_timestamp()}"
    shutil.copytree(zh_root, dest, ignore=shutil.ignore_patterns(*IGNORED_DIRS))
    return dest


def audit_summary(audit: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "missing_on_disk": len(audit.get("missing_on_disk") or []),
        "orphan_lang_trees": len(audit.get("orphan_lang_trees") or []),
        "root_languages_present": bool(audit.get("root_languages_present")),
        "same_rel_path_collisions": audit.get("same_rel_path_collision_count", 0),
        "conflicting_keys": audit.get("conflicting_keys_count", 0),
        "collision_map_issues": len(audit.get("collision_map_issues") or []),
    }


def sync_into_pack(
    extract_root: Path,
    zh_root: Path,
    manifest: Optional[str] = None,
    backup: bool = True,
    backup_base: Path = DEFAULT_BACKUP_BASE,
) -> Dict[str, Any]:
    from extract.sync_to_zh_pack import run_sync

    backup_dir = str(backup_pack(zh_root, backup_base)) if backup else None
    sync = run_sync(extract_root, zh_root, manifest=manifest)
    mods = sync["mods"]
    return {
        "backup_dir": backup_dir,
        "synced": [m for m in mods if m.get("status") == "ok"],
        "unmapped": [m["packageId"] for m in mods if m.get("status") != "ok"],
        "new_key_count": sync["new_key_count"],
        "report_path": sync["report_path"],
        "new_keys_path": sync["new_keys_path"],
    }


def finish_pack_sync(
    extract_root: Path,
    zh_root: Path,
    manifest: Optional[str] = None,
    language: Optional[str] = None,
    apply_renames: bool = False,
    backup: bool = True,
    backup_base: Path = DEFAULT_BACKUP_BASE,
) -> Dict[str, Any]:
    """同步 + 同名文件改名（apply_renames=False 只给计划）+ 审计。"""
    from batch.pack_layout import DEFAULT_LANGUAGE, audit_pack, resolve_filename_collisions

    lang = language or DEFAULT_LANGUAGE
    sync = sync_into_pack(extract_root, zh_root, manifest, backup=backup, backup_base=backup_base)
    renames = resolve_filename_collisions(str(zh_root), lang, apply=apply_renames)
    audit = audit_pack(str(zh_root), lang)
    summary = audit_summary(audit)
    collisions_ok = not apply_renames or summary["same_rel_path_collisions"] == 0
    return {
        "ok": bool(renames.get("ok")) and collisions_ok and summary["missing_on_disk"] == 0,
        "sync": sync,
        "renames": renames,
        "audit": audit,
        "audit_summary": summary,
    }


def run_extract_to_pack(
    modlist: str,
    zh_root: Path,
    version: str,
    output: Optional[Path] = None,
    filter_regex: Optional[str] = None,
    mod_roots: Optional[Sequence[str]] = None,
    language: Optional[str] = None,
    apply_renames: bool = False,
    backup: bool = True,
) -> Dict[str, Any]:
    from extract.batch_extract_modlist import DEFAULT_MOD_ROOTS, extract_from_modlist

    out = output or DEFAULT_EXTRACT_BASE / f"{version}_{_timestamp()}"
    ext = extract_from_modlist(str(modlist), str(out), version, filter_regex, mod_roots or DEFAULT_MOD_ROOTS)
    extract_info = {k: ext[k] for k in ("output", "manifest_path", "success", "failed", "missing")}
    if not ext["success"]:
        return {"ok": False, "error": "没有成功提取的模组", "extract": extract_info}
    result = finish_pack_sync(
        Path(ext["output"]), zh_root, manifest=ext["manifest_path"], language=language,
        apply_renames=apply_renames, backup=backup,
    )
    result["extract"] = extract_info
    return result


# ---------------------------------------------------------------------------
# 交互入口
# ---------------------------------------------------------------------------


def _ask_path(label: str, default: Path) -> Optional[Path]:
    from utils.interaction import safe_input

    raw = safe_input(ui.get_input_prompt(label, default=str(default)))
    if raw is None:
        return None
    return Path(raw.strip().strip('"') or default)


def print_sync(sync: Dict[str, Any]) -> None:
    if sync.get("backup_dir"):
        ui.print_success(f"已备份整合包: {sync['backup_dir']}")
    ui.print_success(f"已同步 {len(sync['synced'])} 个模组，新增待翻译键 {sync['new_key_count']} 个")
    if sync["unmapped"]:
        ui.print_warning(
            f"{len(sync['unmapped'])} 个模组在整合包 LoadFolders.xml 里找不到目录，未同步"
            "（先补 <li> 条目再重跑）："
        )
        for pkg in sync["unmapped"]:
            ui.print_warning(f"  · {pkg}")
    ui.print_info(f"同步报告: {sync['report_path']}")


def print_audit(audit: Dict[str, Any], limit: int = 20) -> None:
    s = audit_summary(audit)
    ui.print_header("整合包审计")
    ui.print_info(
        f"缺失路径 {s['missing_on_disk']}，未加载语言树 {s['orphan_lang_trees']}，"
        f"同名冲突 {s['same_rel_path_collisions']} 组，异义键 {s['conflicting_keys']} 个，"
        f"collision_map 问题 {s['collision_map_issues']} 个"
    )
    for m in (audit.get("missing_on_disk") or [])[:limit]:
        ui.print_warning(f"  · 缺失 v{m['version']}: {m['path']}")
    for o in (audit.get("orphan_lang_trees") or [])[:limit]:
        hint = f" → 可合并到 {o['loaded_counterpart']}" if o.get("loaded_counterpart") else "（LoadFolders 无条目）"
        ui.print_warning(f"  · 未加载: {o['content_root'] or o['path']}{hint}")
    for k in (audit.get("conflicting_keys") or [])[:limit]:
        ui.print_warning(f"  · 异义键 {k.get('key')}")
    if s["root_languages_present"]:
        ui.print_warning("  · 根目录 Languages/ 存在，会与版本树重复加载")


def handle_extract_to_pack() -> None:
    """交互：按启用列表批量提取 → 备份 → 同步进整合包 → 同名文件改名 → 审计。"""
    from batch.pack_layout import audit_pack, resolve_filename_collisions
    from extract.batch_extract_modlist import DEFAULT_MOD_ROOTS, DEFAULT_RJW_FILTER, extract_from_modlist
    from utils.interaction import confirm_action, prompt_choose_from_list, safe_input

    ui.print_section_header("批量提取并同步到整合包", ui.Icons.BATCH)

    modlist = _ask_path("启用列表（ModsConfig.xml 或 RimSort modlist）", DEFAULT_MODS_CONFIG)
    if modlist is None:
        return
    if not modlist.is_file():
        ui.print_error(f"文件不存在: {modlist}")
        return
    zh_root = _ask_path("整合包根目录（含 LoadFolders.xml）", DEFAULT_ZH_PACK)
    if zh_root is None:
        return
    if not (zh_root / "LoadFolders.xml").is_file():
        ui.print_error(f"不是 LoadFolders 整合包: {zh_root}")
        return
    version = prompt_choose_from_list(["1.7", "1.6"], "请选择版本：", default="1")
    if version is None:
        return
    raw = safe_input(ui.get_input_prompt("packageId 过滤正则（回车 = 默认 RJW 系列）", default="默认"))
    if raw is None:
        return
    filter_regex = DEFAULT_RJW_FILTER if raw.strip() in ("", "默认") else raw.strip()
    output = _ask_path("提取输出目录", DEFAULT_EXTRACT_BASE / f"{version}_{_timestamp()}")
    if output is None:
        return
    backup = confirm_action("同步前先备份整合包？（推荐 y）")

    ext = extract_from_modlist(str(modlist), str(output), version, filter_regex, DEFAULT_MOD_ROOTS)
    if not ext["success"]:
        ui.print_error("没有成功提取的模组，已停止")
        return
    if not confirm_action(f"已提取 {ext['success']} 个模组，继续同步到 {zh_root}？"):
        ui.print_info(f"已停止；提取结果保留在 {ext['output']}")
        return

    sync = sync_into_pack(Path(ext["output"]), zh_root, ext["manifest_path"], backup=backup)
    print_sync(sync)

    plan = resolve_filename_collisions(str(zh_root), apply=False)
    if plan.get("rename_count"):
        ui.print_header(f"同名文件冲突：需改名 {plan['rename_count']} 个文件")
        for r in plan["renames"][:30]:
            ui.print_info(f"  · {r['from']} -> {Path(r['to']).name}")
        if confirm_action("执行改名并更新 collision_map.json？"):
            done = resolve_filename_collisions(str(zh_root), apply=True)
            ui.print_success(f"已改名 {done['rename_count']} 个文件")
            for s in done.get("skipped") or []:
                ui.print_warning(f"  · 跳过 {s['file']}: {s['reason']}")
        else:
            ui.print_warning("未改名：游戏里同名文件只会读到其中一个")
    else:
        ui.print_success("没有同名文件冲突")

    print_audit(audit_pack(str(zh_root)))
    if sync["new_key_count"]:
        ui.print_info("下一步：scan-untranslated 找出新增英文条目并翻译")
