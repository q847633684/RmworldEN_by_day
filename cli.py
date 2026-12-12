"""
Day Translation 非交互命令行入口（供脚本 / AI Agent 调用）

所有参数通过命令行提供，不会调用 input()，不进入交互菜单。

用法示例：
  python cli.py import-csv --root "D:/pack" --csv "D:/pack/total_translations.csv" --json
  python cli.py extract-batch --workshop "C:/.../workshop/content/294100" --version 1.7 --output "D:/out" --workers 4 --json
  python cli.py extract --mod-dir "D:/mods/SomeMod" --output "D:/out/SomeMod" --version 1.7 --json
  python cli.py pack-audit --root "D:/pack" --json

输出：
  - 默认：人类可读文本输出到 stdout。
  - --json：仅把结构化结果 JSON 输出到 stdout，其余日志输出到 stderr。

退出码：
  0 成功；1 业务失败（含校验失败）；2 参数错误；130 用户中断
"""

import argparse
import builtins
import contextlib
import json
import sys
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent


class NonInteractiveError(RuntimeError):
    """命令行模式下尝试进行交互输入时抛出。"""


def _setup_noninteractive() -> None:
    """
    禁止任何交互输入。utils.interaction.safe_input 最终也走 input()，
    因此替换 builtins.input 即可让误入的交互分支直接报错，而不是阻塞或静默采用默认值。
    """

    def _refuse_input(prompt: str = "") -> str:
        raise NonInteractiveError(
            f"命令行模式不支持交互输入（提示: {str(prompt).strip()!r}），请通过命令行参数提供"
        )

    builtins.input = _refuse_input


def _force_utf8() -> None:
    """Windows 控制台默认 GBK，中文与 emoji 可能导致 UnicodeEncodeError。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


_RESULT_STREAM = None  # 在 main() 入口内动态捕获 sys.stdout，避免导入时绑定失效
_JSON_ON_ARG_ERROR = False


class _JsonFriendlyArgumentParser(argparse.ArgumentParser):
    """参数错误时若命令行含 --json，同步输出结构化 JSON 到 stdout。"""

    def error(self, message: str):
        if _JSON_ON_ARG_ERROR:
            _write_json({"ok": False, "error": message, "exit_code": 2})
            self.exit(2)
        super().error(message)


def _call(args: argparse.Namespace, fn: Callable[..., Any], *fn_args: Any, **fn_kwargs: Any) -> Any:
    """执行业务函数（stdout 重定向由 main() 统一处理）。"""
    return fn(*fn_args, **fn_kwargs)


def _write_json(payload: Dict[str, Any]) -> None:
    stream = _RESULT_STREAM if _RESULT_STREAM is not None else sys.stdout
    stream.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    stream.flush()


def _emit(args: argparse.Namespace, payload: Dict[str, Any], lines: Optional[List[str]] = None) -> int:
    """输出结果并返回退出码。"""
    ok = bool(payload.get("ok"))
    if args.json:
        _write_json(payload)
    else:
        for line in lines or []:
            print(line)
    return 0 if ok else 1


def _fail(args: argparse.Namespace, message: str, command: str) -> int:
    payload = {"ok": False, "command": command, "error": message}
    if args.json:
        _write_json(payload)
    else:
        print(f"[错误] {message}", file=sys.stderr)
    return 1


def _require_dir(path_str: str, label: str) -> Optional[str]:
    if not Path(path_str).is_dir():
        return f"{label}不存在或不是目录: {path_str}"
    return None


# ---------------------------------------------------------------------------
# 子命令
# ---------------------------------------------------------------------------


def cmd_import_csv(args: argparse.Namespace) -> int:
    """从总 CSV 按 mod 列分片导入到各模组目录。"""
    from batch.handler import batch_import_from_csv

    err = _require_dir(args.root, "批量导出根目录") or (
        None if Path(args.csv).is_file() else f"CSV 文件不存在: {args.csv}"
    )
    if err:
        return _fail(args, err, "import-csv")

    success, total, failed = _call(
        args,
        batch_import_from_csv,
        Path(args.root),
        args.csv,
        language=args.language,
    )
    if total == 0:
        return _fail(args, "总 CSV 中无有效 mod 列或数据", "import-csv")

    payload = {
        "ok": not failed,
        "command": "import-csv",
        "success": success,
        "total": total,
        "failed": list(failed),
    }
    lines = [f"批量导入完成：成功 {success}，失败 {len(failed)}（共 {total} 个模组）"]
    lines += [f"  · {item}" for item in failed]
    return _emit(args, payload, lines)


def cmd_extract_batch(args: argparse.Namespace) -> int:
    """批量提取 Workshop 中指定前缀的模组（默认 Vanilla，传空串扫全部）。"""
    from extract.batch_extract import run_batch_vanilla_extract, scan_vanilla_mods

    err = _require_dir(args.workshop, "Workshop 目录")
    if err:
        return _fail(args, err, "extract-batch")

    mods = scan_vanilla_mods(args.workshop, prefix=args.prefix)
    if not mods:
        label = f"前缀为 {args.prefix!r} 的" if args.prefix else ""
        return _fail(args, f"未找到{label}模组", "extract-batch")

    result = _call(
        args,
        run_batch_vanilla_extract,
        mods,
        args.version,
        Path(args.output),
        args.workers,
    )
    payload = {
        "ok": result.output_dir is not None and not result.failed,
        "command": "extract-batch",
        "found": len(mods),
        "success": result.success_count,
        "failed": [
            {"mod": mod_name, "mod_dir": mod_dir, "reason": reason}
            for mod_name, mod_dir, reason in result.failed
        ],
        "output_dir": result.output_dir,
    }
    lines = [f"批量提取完成：找到 {len(mods)}，成功 {result.success_count}，失败 {len(result.failed)}"]
    if result.output_dir:
        lines.append(f"输出目录: {result.output_dir}")
    lines += [f"  · {m['mod']}: {m['reason']}" for m in payload["failed"]]
    return _emit(args, payload, lines)


def cmd_extract(args: argparse.Namespace) -> int:
    """单个模组提取（使用批量模式的默认选项，不交互）。"""
    from extract.workflow.handler import handle_extract

    err = _require_dir(args.mod_dir, "模组目录")
    if err:
        return _fail(args, err, "extract")

    Path(args.output).mkdir(parents=True, exist_ok=True)
    ret = _call(
        args,
        handle_extract,
        batch_mod_dir=args.mod_dir,
        batch_output_dir=args.output,
        batch_version=args.version,
    )
    ok = ret is not None
    payload = {
        "ok": ok,
        "command": "extract",
        "mod_dir": args.mod_dir,
        "output_dir": args.output,
        "csv_path": (ret[0] or None) if ok else None,
    }
    if not ok:
        payload["error"] = "提取失败（无可提取内容或配置错误），详见日志文件"
    lines = [("提取完成" if ok else "提取失败，详见日志")]
    if ok and payload["csv_path"]:
        lines.append(f"CSV: {payload['csv_path']}")
    return _emit(args, payload, lines)


def cmd_check(args: argparse.Namespace) -> int:
    """校验 Languages/<语言> 下的 XML 可解析性与重复 Keyed 键。"""
    from batch.checks import check_chinese_translations

    err = _require_dir(args.root, "根目录")
    if err:
        return _fail(args, err, "check")

    report = _call(
        args,
        check_chinese_translations,
        args.root,
        language=args.language,
        recursive=args.recursive,
    )
    payload: Dict[str, Any] = {
        "ok": report["ok"],
        "command": "check",
        "root": args.root,
        **report,
    }
    lines = [
        f"校验：检查 {report['xml_files']} 个 XML（{report['lang_dirs_checked']} 个语言目录），"
        f"解析错误 {len(report['parse_errors'])} 个",
        f"重复键：译文相同 {report['duplicate_keys_same_value']} 个，"
        f"译文不同 {report['duplicate_keys_different_value_count']} 个",
    ]
    if report.get("warning"):
        lines.append(f"警告：{report['warning']}")
    for item in report["parse_errors"]:
        lines.append(f"  · 解析失败: {item['file']}: {item['error']}")
    return _emit(args, payload, lines)


def cmd_import_template(args: argparse.Namespace) -> int:
    """导入单个模组的 CSV 到其翻译模板目录。"""
    from import_template.importers import import_translations
    from user_config import UserConfigManager

    csv_file = Path(args.csv)
    if not csv_file.is_file():
        return _fail(args, f"CSV 文件不存在: {args.csv}", "import-template")

    language = args.language or UserConfigManager.get_instance().language_config.get_default_cn_language()
    mod_dir = args.mod_dir
    if not mod_dir:
        csv_parent = csv_file.resolve().parent
        if csv_parent.name == language and csv_parent.parent.name in ("Languages", "Language"):
            mod_dir = str(csv_parent.parent.parent)
        else:
            mod_dir = str(csv_parent)

    err = _require_dir(mod_dir, "模组目录")
    if err:
        return _fail(args, err, "import-template")

    ok = _call(
        args,
        import_translations,
        csv_path=str(csv_file),
        mod_dir=mod_dir,
        merge=not args.no_merge,
        auto_create_templates=True,
        language=language,
    )
    payload: Dict[str, Any] = {
        "ok": bool(ok),
        "command": "import-template",
        "csv": str(csv_file),
        "mod_dir": mod_dir,
        "language": language,
    }
    if not ok:
        payload["error"] = "导入失败（模板目录不存在或 CSV 无有效数据），详见日志"
    return _emit(args, payload, ["导入完成" if ok else "导入失败"])


def cmd_migrate(args: argparse.Namespace) -> int:
    """迁移旧翻译到新模板目录。"""
    from import_template.importers import migrate_translations_to_new
    from user_config import UserConfigManager

    for d in args.old_dirs:
        err = _require_dir(d, "旧翻译目录")
        if err:
            return _fail(args, err, "migrate")
    err = _require_dir(args.new_dir, "新翻译目录")
    if err:
        return _fail(args, err, "migrate")

    language = args.language or UserConfigManager.get_instance().language_config.get_default_cn_language()
    updated = _call(
        args,
        migrate_translations_to_new,
        old_base_dirs=[str(Path(d).resolve()) for d in args.old_dirs],
        new_base_dir=str(Path(args.new_dir).resolve()),
        language=language,
        only_fill_empty=args.only_fill_empty,
        use_scope_mapping=not args.flat,
    )
    payload = {
        "ok": True,
        "command": "migrate",
        "old_dirs": args.old_dirs,
        "new_dir": args.new_dir,
        "updated_files": updated,
    }
    return _emit(args, payload, [f"迁移完成，共更新 {updated} 个文件"])


def cmd_cleanup_keys(args: argparse.Namespace) -> int:
    """清理过时/重复 key 标记条目。"""
    from extract.cleanup_outdated_keys import cleanup_mod_outdated_keys

    err = _require_dir(args.root, "目标目录")
    if err:
        return _fail(args, err, "cleanup-keys")

    deleted, files = _call(args, cleanup_mod_outdated_keys, args.root, language=args.language)
    payload = {
        "ok": True,
        "command": "cleanup-keys",
        "root": args.root,
        "deleted_entries": deleted,
        "modified_files": files,
    }
    return _emit(args, payload, [f"清理完成：删除 {deleted} 条，涉及 {files} 个文件"])


def cmd_resolve_definjected(args: argparse.Namespace) -> int:
    """合并旧聚合 DefType.xml 到新 basename 文件并删除旧聚合文件。"""
    from extract.sync_to_zh_pack import resolve_aggregated_definjected_tree

    err = _require_dir(args.root, "扫描目录")
    if err:
        return _fail(args, err, "resolve-definjected")

    stats = _call(args, resolve_aggregated_definjected_tree, Path(args.root))
    payload = {
        "ok": True,
        "command": "resolve-definjected",
        "root": args.root,
        **stats,
    }
    lines = [
        f"完成：处理 {stats['dirs']} 个目录，迁入 {stats['migrated_keys']} 个 key，"
        f"更新 {stats['updated_files']} 个文件，删除 {stats['deleted_agg']} 个旧聚合文件"
    ]
    return _emit(args, payload, lines)


def cmd_scan_untranslated(args: argparse.Namespace) -> int:
    """扫描汉化包中仍为英文原文的条目，生成 all.json、todo_NN.tsv 与 hints_NN.json。"""
    from batch.untranslated import scan_untranslated

    err = _require_dir(args.root, "汉化包根目录")
    if err:
        return _fail(args, err, "scan-untranslated")

    try:
        summary = _call(
            args,
            scan_untranslated,
            args.root,
            args.out_dir,
            language=args.language,
            chunk_size=args.chunk_size,
            force=args.force,
            include_root=args.include_root,
            with_hints=not args.no_hints,
        )
    except FileExistsError as e:
        return _fail(args, str(e), "scan-untranslated")

    payload = {"ok": True, "command": "scan-untranslated", "root": args.root, **summary}
    lines = [
        f"扫描完成：未翻译 {summary['untranslated_total']} 条，{len(summary['todo_files'])} 个分片",
        f"工作目录: {summary['work_dir']}",
    ]
    return _emit(args, payload, lines)


def cmd_apply_tsv(args: argparse.Namespace) -> int:
    """把 zh_*.tsv 回写到汉化包 XML（默认 dry-run，加 --apply 才写入；--report 输出 Markdown 报告）。"""
    from batch.untranslated import apply_translations, render_markdown_report

    err = _require_dir(args.work_dir, "工作目录") or _require_dir(args.root, "汉化包根目录")
    if err:
        return _fail(args, err, "apply-tsv")
    if not (Path(args.work_dir) / "all.json").is_file():
        return _fail(args, f"工作目录缺少 all.json: {args.work_dir}", "apply-tsv")

    result = _call(
        args, apply_translations, args.work_dir, args.root, apply=args.apply, strict=args.strict
    )
    changes = result.pop("changes", [])
    report_path = None
    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            render_markdown_report({**result, "changes": changes}), encoding="utf-8"
        )

    payload = {
        "command": "apply-tsv",
        "root": args.root,
        "work_dir": args.work_dir,
        "change_count": len(changes),
        "report": str(report_path) if report_path else None,
        **result,
    }
    s = result["stats"]
    lines = [
        f"{'写入' if args.apply else '预检(dry-run)'}：更新 {s['changed']} 条，涉及 {s['files_changed']} 个文件，"
        f"实际写入 {result['written_files']} 个",
        f"跳过：原文相同 {s['identity']}，已是该译文 {s['already_applied']}，"
        f"保留已有中文 {s['kept_existing']}，无译文 {s['no_translation']}；"
        f"不匹配 {result['mismatch_count']}，红线告警 {result['lint_error_count']}",
    ]
    if result.get("blocked_reason"):
        lines.append(f"阻断: {result['blocked_reason']}")
    if result["backup_dir"]:
        lines.append(f"备份: {result['backup_dir']}")
    if report_path:
        lines.append(f"报告: {report_path}")
    return _emit(args, payload, lines)


def cmd_restore(args: argparse.Namespace) -> int:
    """从 apply-tsv 生成的备份还原 XML（默认 dry-run，--apply 才覆盖）。"""
    from batch.untranslated import restore_backup

    err = _require_dir(args.work_dir, "工作目录") or _require_dir(args.root, "汉化包根目录")
    if err:
        return _fail(args, err, "restore")
    result = _call(
        args, restore_backup, args.work_dir, args.root, backup_dir=args.backup_dir, apply=args.apply
    )
    if not result.get("ok"):
        return _fail(args, result.get("error", "还原失败"), "restore")
    payload = {"command": "restore", "root": args.root, **result}
    lines = [
        f"{'还原' if args.apply else '预览(dry-run)'}：备份 {result['backup_dir']}，"
        f"共 {result['file_count']} 个文件，已还原 {result['restored']} 个"
    ]
    return _emit(args, payload, lines)


def _language(args: argparse.Namespace) -> str:
    from user_config import UserConfigManager

    return args.language or UserConfigManager.get_instance().language_config.get_default_cn_language()


def cmd_pack_audit(args: argparse.Namespace) -> int:
    """LoadFolders 整合包结构审计：缺失路径、死副本、根 Languages、同名冲突、异义键、同步映射漂移。"""
    from batch.pack_layout import audit_pack

    err = _require_dir(args.root, "汉化包根目录")
    if err:
        return _fail(args, err, "pack-audit")
    result = _call(args, audit_pack, args.root, language=_language(args))
    if not result.get("load_folders"):
        return _fail(args, result.get("error", "不是 LoadFolders 整合包"), "pack-audit")
    payload = {"command": "pack-audit", "root": args.root, **result}
    lines = [
        f"版本块 {', '.join(result['versions'])}，加载条目 {result['loaded_entry_count']} 个",
        f"缺失路径 {len(result['missing_on_disk'])}，未加载语言树 {len(result['orphan_lang_trees'])}，"
        f"根目录 Languages {'存在' if result['root_languages_present'] else '无'}",
        f"同相对路径冲突 {result['same_rel_path_collision_count']} 组，异义键 {result['conflicting_keys_count']} 个，"
        f"同步映射漂移 {len(result['sync_map_drift'])} 个，collision_map 问题 {len(result['collision_map_issues'])} 个",
    ]
    for m in result["missing_on_disk"]:
        lines.append(f"  · 缺失 v{m['version']}: {m['path']}")
    for o in result["orphan_lang_trees"]:
        lines.append(f"  · 未加载: {o['path']}（{o['xml_files']} 个 XML）")
    for g in result["same_rel_path_collisions"]:
        roots = ", ".join(f"{f['content_root']}({f['key_count']})" for f in g["files"])
        lines.append(f"  · 冲突 v{g['version']} {g['rel']}: {roots}；共享键 {g['shared_keys_count']}")
    return _emit(args, payload, lines)


def cmd_resolve_collisions(args: argparse.Namespace) -> int:
    """同相对路径冲突文件在各内容根内改唯一名，并写 collision_map.json（默认 dry-run）。"""
    from batch.pack_layout import resolve_filename_collisions

    err = _require_dir(args.root, "汉化包根目录")
    if err:
        return _fail(args, err, "resolve-filename-collisions")
    result = _call(
        args, resolve_filename_collisions, args.root, language=_language(args), apply=args.apply
    )
    if "error" in result:
        return _fail(args, result["error"], "resolve-filename-collisions")
    payload = {"command": "resolve-filename-collisions", "root": args.root, **result}
    lines = [
        f"{'改名' if args.apply else '预览(dry-run)'}：冲突 {result['collision_group_count']} 组，"
        f"改名 {result['rename_count']} 个文件，跳过 {len(result['skipped'])} 个"
    ]
    lines += [f"  · {r['from']} -> {r['to']}" for r in result["renames"]]
    lines += [f"  · 跳过 {s['file']}: {s['reason']}" for s in result["skipped"]]
    if args.apply and result["rename_count"]:
        lines.append(f"映射: {result['map_path']}")
    return _emit(args, payload, lines)


def cmd_merge_lang_tree(args: argparse.Namespace) -> int:
    """把未加载的语言树并入已加载内容根（已有中文优先），再删除源树（默认 dry-run）。"""
    from batch.pack_layout import merge_lang_tree

    err = _require_dir(args.root, "汉化包根目录")
    if err:
        return _fail(args, err, "merge-lang-tree")
    result = _call(
        args, merge_lang_tree, args.root, args.from_root, args.to_root,
        language=_language(args), apply=args.apply, delete_source=not args.keep_source,
    )
    if not result.get("ok"):
        return _fail(args, result.get("error", "合并失败"), "merge-lang-tree")
    payload = {"command": "merge-lang-tree", "root": args.root, **result}
    lines = [
        f"{'合并' if args.apply else '预览(dry-run)'}：{result['from']} -> {result['to']}",
        f"整份复制 {len(result['copy_files'])} 个，按 key 合并 {len(result['merge_files'])} 个，"
        f"中文冲突 {result['conflict_count']} 条（保留目标）",
    ]
    lines += [f"  · 冲突 {c['file']} {c['key']}: 保留「{c['kept_target']}」 舍弃「{c['dropped_source']}」"
              for c in result["conflicts"]]
    if result["deleted"]:
        lines.append(f"已删除: {', '.join(result['deleted'])}")
    return _emit(args, payload, lines)


def cmd_extract_to_pack(args: argparse.Namespace) -> int:
    """按启用列表批量提取 → 备份 → 同步进整合包 → 同名文件改名（--apply-renames）→ 审计。"""
    from extract.pack_pipeline import run_extract_to_pack

    if not Path(args.modlist).is_file():
        return _fail(args, f"启用列表不存在: {args.modlist}", "extract-to-pack")
    err = _require_dir(args.zh_root, "汉化包根目录")
    if err:
        return _fail(args, err, "extract-to-pack")
    if not (Path(args.zh_root) / "LoadFolders.xml").is_file():
        return _fail(args, f"不是 LoadFolders 整合包: {args.zh_root}", "extract-to-pack")
    filter_regex = None if args.filter_regex == "" else args.filter_regex
    if args.filter_regex is None:
        from extract.batch_extract_modlist import DEFAULT_RJW_FILTER

        filter_regex = DEFAULT_RJW_FILTER
    result = _call(
        args, run_extract_to_pack, args.modlist, Path(args.zh_root), args.version,
        output=Path(args.output) if args.output else None, filter_regex=filter_regex,
        language=_language(args), apply_renames=args.apply_renames, backup=not args.no_backup,
    )
    if "error" in result:
        return _fail(args, result["error"], "extract-to-pack")
    sync, renames, summary = result["sync"], result["renames"], result["audit_summary"]
    payload = {
        "ok": result["ok"],
        "command": "extract-to-pack",
        "zh_root": args.zh_root,
        "extract": result["extract"],
        "backup_dir": sync["backup_dir"],
        "synced_count": len(sync["synced"]),
        "unmapped": sync["unmapped"],
        "new_key_count": sync["new_key_count"],
        "report_path": sync["report_path"],
        "rename_mode": renames.get("mode"),
        "rename_count": renames.get("rename_count", 0),
        "renames": renames.get("renames", []),
        "audit_summary": summary,
        "orphan_lang_trees": result["audit"].get("orphan_lang_trees", []),
    }
    ext = result["extract"]
    lines = [
        f"提取：成功 {ext['success']}，失败 {len(ext['failed'])}，未找到 {len(ext['missing'])}（输出 {ext['output']}）",
        f"同步：{len(sync['synced'])} 个模组，新增键 {sync['new_key_count']} 个；未映射 {len(sync['unmapped'])} 个",
        f"改名（{renames.get('mode')}）：{renames.get('rename_count', 0)} 个文件",
        f"审计：缺失 {summary['missing_on_disk']}，未加载语言树 {summary['orphan_lang_trees']}，"
        f"同名冲突 {summary['same_rel_path_collisions']}，异义键 {summary['conflicting_keys']}",
    ]
    if sync["backup_dir"]:
        lines.append(f"备份: {sync['backup_dir']}")
    lines += [f"  · 未映射: {pkg}" for pkg in sync["unmapped"]]
    return _emit(args, payload, lines)


def cmd_sync_to_zh_pack(args: argparse.Namespace) -> int:
    """把提取结果同步进 LoadFolders 整合包（目标目录按 LoadFolders，文件名按 collision_map.json）。"""
    from extract.sync_to_zh_pack import run_sync

    err = _require_dir(args.extract_root, "提取输出根目录") or _require_dir(args.zh_root, "汉化包根目录")
    if err:
        return _fail(args, err, "sync-to-zh-pack")
    result = _call(args, run_sync, Path(args.extract_root), Path(args.zh_root), manifest=args.manifest)
    mods = result["mods"]
    unmapped = [m["packageId"] for m in mods if m["status"] != "ok"]
    payload = {
        "ok": True,
        "command": "sync-to-zh-pack",
        "zh_root": args.zh_root,
        "unmapped": unmapped,
        **result,
    }
    lines = [
        f"{m['packageId']} -> {m.get('zh_folder')} [{m.get('folder_source')}] "
        f"files={m.get('files', 0)} kept={m.get('kept', 0)} filled={m.get('filled', 0)} new={m.get('new_count', 0)}"
        for m in mods if m["status"] == "ok"
    ]
    if unmapped:
        lines.append(f"未映射（跳过）: {', '.join(unmapped)}")
    lines.append(f"新增键 {result['new_key_count']} 个；报告 {result['report_path']}")
    return _emit(args, payload, lines)


def cmd_doctor(args: argparse.Namespace) -> int:
    """环境自检：Python 依赖、配置、术语表、Java/Maven、翻译器 jar 等。"""
    from batch.doctor import run_doctor

    report = _call(args, run_doctor)
    payload = {"command": "doctor", **report}
    lines = [f"[{c['status']}] {c['name']}: {c['detail']}" for c in report["checks"]]
    lines.append(f"结果：fail {report['fail_count']}，warn {report['warn_count']}")
    return _emit(args, payload, lines)


def cmd_translate(args: argparse.Namespace) -> int:
    """机器翻译 CSV（占位符保护 → 翻译 → 恢复）。依赖 Java 翻译器 / 阿里云 / 配置中的 API。"""
    from translate.unified_translator import UnifiedTranslator

    csv_path = Path(args.csv)
    if not csv_path.is_file():
        return _fail(args, f"CSV 文件不存在: {args.csv}", "translate")
    out = args.out or None
    try:
        ok = _call(args, UnifiedTranslator().translate_csv, str(csv_path), out, translator_type=args.engine)
    except Exception as e:  # pylint: disable=broad-except
        return _fail(args, f"翻译失败: {type(e).__name__}: {e}", "translate")
    payload = {
        "ok": bool(ok),
        "command": "translate",
        "csv": str(csv_path),
        "output": out,
        "engine": args.engine,
    }
    if not ok:
        payload["error"] = "翻译未成功完成，详见日志"
    return _emit(args, payload, ["翻译完成" if ok else "翻译失败，详见日志"])


def cmd_restore_placeholders(args: argparse.Namespace) -> int:
    """恢复 CSV 翻译列中的占位符（如 (PH_1) → 原始文本）。"""
    from translate.core.placeholders import PlaceholderManager

    csv_path = Path(args.csv)
    if not csv_path.is_file():
        return _fail(args, f"CSV 文件不存在: {args.csv}", "restore-placeholders")
    ok, count = _call(args, PlaceholderManager().restore_csv_translated_column, str(csv_path))
    payload = {
        "ok": bool(ok),
        "command": "restore-placeholders",
        "csv": str(csv_path),
        "restored_count": count if ok else 0,
    }
    if not ok:
        payload["error"] = "恢复失败：请确认 CSV 含 key / text / translated 列"
    return _emit(args, payload, [f"占位符已恢复，共 {count} 条" if ok else "恢复失败"])


def cmd_repair(args: argparse.Namespace) -> int:
    """修补 Keyed / DefInjected 中的异常译文（默认用 Google 重译，需 deep-translator）。"""
    from repair_translation.repair import scan_and_repair_folder

    err = _require_dir(args.folder, "目录")
    if err:
        return _fail(args, err, "repair")
    try:
        fixed = _call(args, scan_and_repair_folder, args.folder, None, args.language)
    except Exception as e:  # pylint: disable=broad-except
        return _fail(args, f"修补失败: {type(e).__name__}: {e}", "repair")
    payload = {"ok": True, "command": "repair", "folder": args.folder, "fixed_count": fixed}
    return _emit(args, payload, [f"修补完成，共修复 {fixed} 条"])


def cmd_glossary(args: argparse.Namespace) -> int:
    """术语表：search / set / delete / import（自定义表优先，基础词典走 SQLite 缓存）。"""
    from glossary import custom

    action = args.action
    if action == "search":
        if args.from_tsv:
            tsv_path = Path(args.from_tsv)
            if not tsv_path.is_file():
                return _fail(args, f"TSV 文件不存在: {args.from_tsv}", "glossary")
            texts = []
            with open(tsv_path, encoding="utf-8-sig") as f:
                for line in f:
                    parts = line.rstrip("\r\n").split("\t")
                    if parts and parts[-1].strip():
                        texts.append(parts[-1])
            hints = _call(args, custom.extract_hints_for_texts, texts)
            payload = {
                "ok": True,
                "command": "glossary",
                "action": "search",
                "from_tsv": args.from_tsv,
                "custom_count": len(hints["custom"]),
                "official_count": len(hints["official"]),
                **hints,
            }
            lines = [f"命中：自定义 {len(hints['custom'])} 条，官方 {len(hints['official'])} 条"]
            return _emit(args, payload, lines)

        if args.queries:
            batch_res = _call(
                args,
                custom.search_batch,
                args.queries,
                exact=args.exact,
                limit_per_query=args.limit,
                include_base=not args.no_base,
            )
            payload = {
                "ok": True,
                "command": "glossary",
                "action": "search",
                "query_count": len(batch_res),
                "results": batch_res,
            }
            lines = [f"{q}: {len(v)} 条" for q, v in batch_res.items()] or ["无匹配"]
            return _emit(args, payload, lines)

        results = _call(
            args,
            custom.search,
            args.query,
            exact=args.exact,
            limit=args.limit,
            include_base=not args.no_base,
        )
        payload = {"ok": True, "command": "glossary", "action": "search", "count": len(results), "results": results}
        lines = [f"{r['source']}: {r['english']} -> {r['chinese']}" for r in results] or ["无匹配"]
        return _emit(args, payload, lines)

    if action == "set":
        base_hits = _call(args, custom.base_translations_for, args.en)
        result = _call(
            args,
            custom.upsert,
            args.en,
            args.zh,
            context=args.context,
            note=args.note,
        )
        payload = {
            "ok": True,
            "command": "glossary",
            "action": "set",
            "result": result["action"],
            "entry": result["entry"],
            "overrides_base": base_hits,
        }
        lines = [f"{result['action']}: {args.en} -> {args.zh}"]
        if base_hits:
            lines.append("覆盖基础词典: " + "; ".join(f"{h['source']}={h['chinese']}" for h in base_hits))
        return _emit(args, payload, lines)

    if action == "delete":
        removed = _call(args, custom.delete, args.en)
        payload = {"ok": removed, "command": "glossary", "action": "delete", "english": args.en, "removed": removed}
        if not removed:
            payload["error"] = "自定义表中没有该英文术语"
        return _emit(args, payload, ["已删除" if removed else "未找到"])

    if action == "audit":
        from glossary.audit import audit_glossary

        result = _call(args, audit_glossary, work_dir=args.work_dir)
        payload = {"command": "glossary", "action": "audit", **result}
        lines = [
            f"自定义 {result['custom_count']} 条；与基础词典冲突 {result['custom_vs_base_count']} 条；"
            f"自身禁用词冲突 {result['self_forbidden_count']} 条"
        ]
        if "work_violation_count" in result:
            lines.append(
                f"工作目录检查 {result.get('work_checked_items', 0)} 条，违规 {result['work_violation_count']} 条"
            )
        return _emit(args, payload, lines)

    if action == "import":
        err = None if Path(args.tsv).is_file() else f"TSV 文件不存在: {args.tsv}"
        if err:
            return _fail(args, err, "glossary")
        stats = _call(args, custom.import_tsv, Path(args.tsv))
        payload = {"ok": True, "command": "glossary", "action": "import", **stats}
        return _emit(args, payload, [f"导入完成：新增 {stats['added']}，更新 {stats['updated']}，跳过 {stats['skipped']}"])

    return _fail(args, f"未知操作: {action}", "glossary")


# ---------------------------------------------------------------------------
# 参数解析
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = _JsonFriendlyArgumentParser(
        prog="cli.py",
        description="Day Translation 非交互命令行（所有参数必须显式提供）",
    )
    sub = parser.add_subparsers(
        dest="command", required=True, metavar="COMMAND", parser_class=_JsonFriendlyArgumentParser
    )

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--json", action="store_true", help="结果以 JSON 输出到 stdout")

    p = sub.add_parser("import-csv", help="从总 CSV 按 mod 列分片导入各模组目录")
    add_common(p)
    p.add_argument("--root", required=True, help="批量导出根目录（各模组所在父目录）")
    p.add_argument("--csv", required=True, help="总 CSV 路径（含 mod 列）")
    p.add_argument("--language", default=None, help="语言目录名，默认取配置中的中文语言")
    p.set_defaults(func=cmd_import_csv)

    p = sub.add_parser("extract-batch", help="批量提取 Workshop 中指定前缀模组（默认 Vanilla）")
    add_common(p)
    p.add_argument("--workshop", required=True, help="Workshop 内容目录，如 .../steamapps/workshop/content/294100")
    p.add_argument("--version", required=True, help="游戏版本目录，如 1.7")
    p.add_argument("--output", required=True, help="输出根目录，每个模组导出到 其下/模组名/")
    p.add_argument("--workers", type=int, default=4, help="并行进程数 1-8，默认 4（1 为顺序执行）")
    p.add_argument("--prefix", default="Vanilla", help="模组名前缀，默认 Vanilla；传空串 '' 扫全部")
    p.set_defaults(func=cmd_extract_batch)

    p = sub.add_parser("extract", help="提取单个模组（批量模式默认选项）")
    add_common(p)
    p.add_argument("--mod-dir", required=True, help="模组根目录")
    p.add_argument("--output", required=True, help="输出目录")
    p.add_argument("--version", default=None, help="版本目录，如 1.7；模组含 LoadFolders.xml 时用于选择版本")
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("check", help="校验 Languages/<语言> 的 XML 可解析性与重复 Keyed 键")
    add_common(p)
    p.add_argument("--root", required=True, help="汉化包根目录")
    p.add_argument("--language", default=None, help="语言目录名，默认取配置中的中文语言")
    p.add_argument("--recursive", "--all", dest="recursive", action="store_true", help="递归校验所有子目录（含版本目录如 1.7/）")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("import-template", help="导入单个模组 CSV 到其翻译模板目录")
    add_common(p)
    p.add_argument("--csv", required=True, help="翻译 CSV 路径")
    p.add_argument("--mod-dir", default=None, help="目标模组目录；省略时从 CSV 路径自动推导")
    p.add_argument("--language", default=None, help="语言目录名，默认取配置中的中文语言")
    p.add_argument("--no-merge", action="store_true", help="不合并现有翻译，直接覆盖")
    p.set_defaults(func=cmd_import_template)

    p = sub.add_parser("migrate", help="迁移旧翻译到新模板目录")
    add_common(p)
    p.add_argument("--old-dirs", nargs="+", required=True, metavar="DIR", help="一个或多个旧翻译根目录（后者覆盖前者）")
    p.add_argument("--new-dir", required=True, help="新翻译根目录")
    p.add_argument("--language", default=None, help="语言目录名，默认取配置中的中文语言")
    p.add_argument("--only-fill-empty", action="store_true", help="仅填充空项，不覆盖已有内容")
    p.add_argument("--flat", action="store_true", help="扁平模式（不按路径映射，仅按 key 匹配）")
    p.set_defaults(func=cmd_migrate)

    p = sub.add_parser("cleanup-keys", help="删除带「过时key/重复key，需删除」注释的条目")
    add_common(p)
    p.add_argument("--root", required=True, help="模组目录或汉化包目录（递归扫描 Languages）")
    p.add_argument("--language", default=None, help="语言目录名，默认取配置中的中文语言")
    p.set_defaults(func=cmd_cleanup_keys)

    p = sub.add_parser("resolve-definjected", help="合并旧 DefType.xml 聚合文件到新 basename 并删除旧文件")
    add_common(p)
    p.add_argument("--root", required=True, help="汉化包根、版本槽或单个模组目录")
    p.set_defaults(func=cmd_resolve_definjected)

    p = sub.add_parser("scan-untranslated", help="扫描仍为英文原文的条目，生成 all.json、todo_NN.tsv 与 hints_NN.json")
    add_common(p)
    p.add_argument("--root", required=True, help="汉化包根目录（如 Vanilla-Expanded-ZH）")
    p.add_argument("--out-dir", required=True, help="工作目录（须为新目录，已有 all.json 时需 --force）")
    p.add_argument("--chunk-size", type=int, default=250, help="每个 todo 分片的条数，默认 250")
    p.add_argument("--language", default=None, help="语言目录名，默认取配置中的中文语言")
    p.add_argument("--force", action="store_true", help="覆盖工作目录中已有的 all.json 与 todo 分片")
    p.add_argument("--include-root", action="store_true", help="同时扫描根目录 Languages/（默认跳过，避免与版本树重复）")
    p.add_argument("--no-hints", action="store_true", help="跳过生成 hints_NN.json 术语提示文件")
    p.set_defaults(func=cmd_scan_untranslated)

    p = sub.add_parser("apply-tsv", help="把 zh_*.tsv 回写到汉化包 XML（默认 dry-run）")
    add_common(p)
    p.add_argument("--work-dir", required=True, help="scan-untranslated 的工作目录（含 all.json 与 zh_*.tsv）")
    p.add_argument("--root", required=True, help="汉化包根目录（与 scan 时一致）")
    p.add_argument("--apply", action="store_true", help="真正写入 XML；不加则只预检")
    p.add_argument("--strict", action="store_true", help="红线 lint 违例时阻断写入并返回 ok=false")
    p.add_argument("--report", default=None, metavar="PATH", help="输出 Markdown 改动报告到该路径")
    p.set_defaults(func=cmd_apply_tsv)

    p = sub.add_parser("restore", help="从 apply-tsv 备份还原 XML（默认 dry-run）")
    add_common(p)
    p.add_argument("--work-dir", required=True, help="scan-untranslated 的工作目录（其下 backup/ 存放备份）")
    p.add_argument("--root", required=True, help="汉化包根目录")
    p.add_argument("--backup-dir", default=None, help="指定备份目录；省略则取最新一次备份")
    p.add_argument("--apply", action="store_true", help="真正覆盖还原；不加只预览")
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("pack-audit", help="LoadFolders 整合包结构审计（死副本、同名冲突、异义键、映射漂移）")
    add_common(p)
    p.add_argument("--root", required=True, help="汉化包根目录（含 LoadFolders.xml）")
    p.add_argument("--language", default=None, help="语言目录名，默认取配置中的中文语言")
    p.set_defaults(func=cmd_pack_audit)

    p = sub.add_parser(
        "resolve-filename-collisions",
        help="同相对路径冲突文件在各内容根内改唯一名并记录 collision_map.json（默认 dry-run）",
    )
    add_common(p)
    p.add_argument("--root", required=True, help="汉化包根目录（含 LoadFolders.xml）")
    p.add_argument("--language", default=None, help="语言目录名，默认取配置中的中文语言")
    p.add_argument("--apply", action="store_true", help="真正改名；不加只预览")
    p.set_defaults(func=cmd_resolve_collisions)

    p = sub.add_parser("merge-lang-tree", help="把未加载的语言树并入已加载内容根并删除源树（默认 dry-run）")
    add_common(p)
    p.add_argument("--root", required=True, help="汉化包根目录")
    p.add_argument("--from", dest="from_root", required=True, help="源内容根（相对包根），如 1.6/RJWPE/Ideology")
    p.add_argument("--to", dest="to_root", required=True, help="目标内容根（LoadFolders 中的路径），如 1.6/RJWPE/1.6/Ideology")
    p.add_argument("--language", default=None, help="语言目录名，默认取配置中的中文语言")
    p.add_argument("--keep-source", action="store_true", help="合并后保留源语言树")
    p.add_argument("--apply", action="store_true", help="真正合并；不加只预览")
    p.set_defaults(func=cmd_merge_lang_tree)

    p = sub.add_parser(
        "sync-to-zh-pack",
        help="把提取结果同步进整合包（保留已有中文；目录按 LoadFolders，文件名按 collision_map.json）",
    )
    add_common(p)
    p.add_argument("--extract-root", required=True, help="提取输出根目录（子目录名 = packageId，或配合 --manifest）")
    p.add_argument("--zh-root", required=True, help="汉化包根目录（含 LoadFolders.xml）")
    p.add_argument("--manifest", default=None, help="extract_manifest.json（packageId 与输出目录对应）")
    p.set_defaults(func=cmd_sync_to_zh_pack)

    p = sub.add_parser(
        "extract-to-pack",
        help="按启用列表批量提取→备份→同步进整合包→同名文件改名→审计（改名默认只预览）",
    )
    add_common(p)
    p.add_argument("--modlist", required=True, help="ModsConfig.xml 或 RimSort modlist XML")
    p.add_argument("--zh-root", required=True, help="汉化包根目录（含 LoadFolders.xml）")
    p.add_argument("--version", required=True, help="游戏版本目录，如 1.7")
    p.add_argument("--output", default=None, help="提取输出目录；省略则 .cache/pack_extract/<版本>_<时间戳>")
    p.add_argument("--filter-regex", default=None, help="packageId 过滤正则；省略用默认 RJW 系列，'' 不过滤")
    p.add_argument("--language", default=None, help="语言目录名，默认取配置中的中文语言")
    p.add_argument("--apply-renames", action="store_true", help="执行同名文件改名；不加只预览")
    p.add_argument("--no-backup", action="store_true", help="同步前不备份整合包")
    p.set_defaults(func=cmd_extract_to_pack)

    p = sub.add_parser("doctor", help="环境自检（Python 依赖、配置、术语表、Java/Maven、翻译器 jar）")
    add_common(p)
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("translate", help="机器翻译 CSV（占位符保护→翻译→恢复）")
    add_common(p)
    p.add_argument("--csv", required=True, help="输入 CSV 路径")
    p.add_argument("--out", default=None, help="输出 CSV 路径，省略则自动生成")
    p.add_argument("--engine", default="auto", choices=["auto", "java", "python"], help="翻译器类型，默认 auto")
    p.set_defaults(func=cmd_translate)

    p = sub.add_parser("restore-placeholders", help="恢复 CSV 翻译列中的占位符")
    add_common(p)
    p.add_argument("--csv", required=True, help="含 key / text / translated 列的 CSV")
    p.set_defaults(func=cmd_restore_placeholders)

    p = sub.add_parser("repair", help="修补 Keyed/DefInjected 中的异常译文（Google 重译）")
    add_common(p)
    p.add_argument("--folder", required=True, help="模组根、语言目录或汉化包目录")
    p.add_argument("--language", default="ChineseSimplified", help="语言目录名，默认 ChineseSimplified")
    p.set_defaults(func=cmd_repair)

    p = sub.add_parser("glossary", help="术语表：查询 / 新增修正 / 删除 / 批量导入（自定义表优先）")
    gsub = p.add_subparsers(
        dest="action", required=True, metavar="ACTION", parser_class=_JsonFriendlyArgumentParser
    )

    g = gsub.add_parser("search", help="查询术语（支持单查 --query、批量 --queries、分片 --from-tsv）")
    add_common(g)
    qgrp = g.add_mutually_exclusive_group(required=True)
    qgrp.add_argument("--query", help="单个查询词（英文或中文子串）")
    qgrp.add_argument("--queries", nargs="+", metavar="Q", help="批量查询多个词")
    qgrp.add_argument("--from-tsv", metavar="FILE", help="从 todo_NN.tsv 自动提取命中术语")
    g.add_argument("--exact", action="store_true", help="只按英文精确匹配（忽略大小写）")
    g.add_argument("--limit", type=int, default=50)
    g.add_argument("--no-base", action="store_true", help="只查自定义表，不查基础词典")
    g.set_defaults(func=cmd_glossary)

    g = gsub.add_parser("set", help="新增或修正一条术语（同英文则覆盖）")
    add_common(g)
    g.add_argument("--en", required=True, help="英文原文")
    g.add_argument("--zh", required=True, help="中文译法")
    g.add_argument("--context", default="", help="语境说明，如 body parts")
    g.add_argument("--note", default="", help="备注")
    g.set_defaults(func=cmd_glossary)

    g = gsub.add_parser("audit", help="术语一致性检查（自定义 vs 基础词典；可选检查翻译工作目录）")
    add_common(g)
    g.add_argument("--work-dir", default=None, help="可选：scan-untranslated 的工作目录，检查译文是否用了规定译名/禁用词")
    g.set_defaults(func=cmd_glossary)

    g = gsub.add_parser("delete", help="从自定义表删除一条术语")
    add_common(g)
    g.add_argument("--en", required=True)
    g.set_defaults(func=cmd_glossary)

    g = gsub.add_parser("import", help="批量导入 TSV（english<TAB>chinese[<TAB>context[<TAB>note]]）")
    add_common(g)
    g.add_argument("--tsv", required=True)
    g.set_defaults(func=cmd_glossary)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    global _RESULT_STREAM, _JSON_ON_ARG_ERROR
    _force_utf8()
    _setup_noninteractive()
    _RESULT_STREAM = sys.stdout
    raw_argv = argv if argv is not None else sys.argv[1:]
    _JSON_ON_ARG_ERROR = "--json" in raw_argv
    args = build_parser().parse_args(raw_argv)
    # --json 时，业务执行期间（包括模块导入时的日志/提示）的 stdout 全部改走 stderr
    redirect = contextlib.redirect_stdout(sys.stderr) if args.json else contextlib.nullcontext()
    try:
        with redirect:
            return args.func(args)
    except NonInteractiveError as e:
        return _fail(args, str(e), args.command)
    except KeyboardInterrupt:
        return 130
    except Exception as e:  # pylint: disable=broad-except
        traceback.print_exc(file=sys.stderr)
        return _fail(args, f"{type(e).__name__}: {e}", args.command)


if __name__ == "__main__":
    # Windows 下 ProcessPoolExecutor 使用 spawn，必须保留此守卫
    sys.exit(main())
