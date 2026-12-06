"""非交互批量提取 Vanilla 前缀模组 → 临时目录（1.7）。"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from extract.batch_extract import (
    DEFAULT_WORKSHOP_CONTENT,
    _batch_extract_one,
    scan_vanilla_mods,
)
from utils.rimworld_about import (
    get_package_id_from_about,
    sanitize_mod_name_for_path,
)

BATCH_VERSION = "1.7"
OUTPUT_BASE = Path(r"C:\Users\21061\Desktop\vanilla_extract_out_1.7")
MAX_WORKERS = 4
LOG = Path(r"C:\Users\21061\Desktop\RmworldEN_by_day\logs\vanilla_batch_1.7_rerun.log")


def main() -> int:
    OUTPUT_BASE.mkdir(parents=True, exist_ok=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    vanilla_list = scan_vanilla_mods(DEFAULT_WORKSHOP_CONTENT)
    lines = [f"Found {len(vanilla_list)} Vanilla mods; output={OUTPUT_BASE}"]
    print(lines[-1], flush=True)

    tasks = []
    seen_safe: dict[str, str] = {}
    for mod_dir, mod_name in vanilla_list:
        safe_name = sanitize_mod_name_for_path(mod_name) or Path(mod_dir).name
        if safe_name in seen_safe:
            pkg = get_package_id_from_about(mod_dir) or Path(mod_dir).name
            safe_name = f"{safe_name}__{sanitize_mod_name_for_path(pkg) or pkg}"
            msg = f"Name collision -> {safe_name}"
            lines.append(msg)
            print(msg, flush=True)
        seen_safe[safe_name] = mod_name
        out_dir = str(OUTPUT_BASE / safe_name)
        tasks.append((mod_dir, out_dir, BATCH_VERSION, mod_name, safe_name))

    success_list: list[tuple[str, str, str]] = []
    failed: list[tuple[str, str, str]] = []
    with ProcessPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futs = {executor.submit(_batch_extract_one, t): t for t in tasks}
        done = 0
        for fut in as_completed(futs):
            mod_name, mod_dir, safe_name, ok, err = fut.result()
            done += 1
            if ok:
                success_list.append((mod_dir, mod_name, safe_name))
                msg = f"[{done}/{len(tasks)}] OK {mod_name}"
            else:
                failed.append((mod_name, mod_dir, err or "unknown"))
                msg = f"[{done}/{len(tasks)}] FAIL {mod_name}: {err}"
            lines.append(msg)
            print(msg, flush=True)

    if success_list:
        from extract.workflow.manager import (
            _parse_load_folders_from_mod,
            generate_total_load_folders_xml,
        )

        total_entries = []
        for mod_dir, mod_name, safe_name in success_list:
            package_id = get_package_id_from_about(mod_dir)
            li_attrs, ordered_paths = _parse_load_folders_from_mod(
                mod_dir, BATCH_VERSION
            )
            comment_first = f"<!-- {mod_name} -->"
            if not ordered_paths:
                attrs = {"IfModActive": package_id} if package_id else {}
                total_entries.append((safe_name, attrs, comment_first))
            else:
                seen_out: set[str] = set()
                for i, path in enumerate(ordered_paths):
                    path_norm = (path or "").strip().replace("\\", "/")
                    if path_norm in ("", "/", "."):
                        out_path = safe_name
                    else:
                        out_path = f"{safe_name}/{path_norm}"
                    if out_path in seen_out:
                        continue
                    seen_out.add(out_path)
                    attrs = dict(li_attrs.get(path, {}))
                    if not attrs and package_id:
                        attrs = {"IfModActive": package_id}
                    total_entries.append(
                        (out_path, attrs, comment_first if i == 0 else None)
                    )
        xml_path = generate_total_load_folders_xml(
            str(OUTPUT_BASE), BATCH_VERSION, total_entries
        )
        msg = f"LoadFolders -> {xml_path}"
        lines.append(msg)
        print(msg, flush=True)

    # 抽查 Achievements 命名
    ach = (
        OUTPUT_BASE
        / "Vanilla Achievements Expanded"
        / "1.7"
        / "Languages"
        / "ChineseSimplified"
        / "DefInjected"
        / "AchievementsExpanded.AchievementDef"
    )
    if ach.is_dir():
        names = sorted(p.name for p in ach.glob("*.xml"))
        msg = f"Achievements sample names: {names[:8]}"
        lines.append(msg)
        print(msg, flush=True)
        bad = [n for n in names if n == "AchievementsExpanded.AchievementDef.xml"]
        if bad:
            lines.append("WARN: still has aggregated DefType.xml naming")
            print(lines[-1], flush=True)
        else:
            lines.append("Achievements naming OK (split basenames)")
            print(lines[-1], flush=True)

    summary = f"DONE success={len(success_list)} failed={len(failed)}"
    lines.append(summary)
    print(summary, flush=True)
    for name, _d, err in failed:
        lines.append(f"  FAIL {name}: {err}")
        print(lines[-1], flush=True)

    LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Log -> {LOG}", flush=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
