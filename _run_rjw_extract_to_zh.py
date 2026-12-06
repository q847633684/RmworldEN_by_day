"""提取启用列表中的 RJW 相关模组 → 临时目录 → 合并进 rjw-zh（保留中文，记录新增）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from extract.workflow.handler import handle_extract
from utils.rimworld_about import sanitize_mod_name_for_path
from utils.ui_style import ui

ENABLED = Path(r"C:\Users\21061\Desktop\RmworldEN_by_day\_enabled_rjw_mods.json")
EXTRACT_OUT = Path(r"C:\Users\21061\Desktop\rjw_extract_out_1.6")
ZH_ROOT = Path(r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\rjw-zh")
BATCH_VERSION = "1.6"
LOG = Path(r"C:\Users\21061\Desktop\RmworldEN_by_day\logs\rjw_extract_to_zh.log")


def main() -> int:
    mods = json.loads(ENABLED.read_text(encoding="utf-8"))
    EXTRACT_OUT.mkdir(parents=True, exist_ok=True)
    lines = [f"mods={len(mods)} extract={EXTRACT_OUT} zh={ZH_ROOT}"]
    print(lines[-1], flush=True)

    manifest_mods = []
    ok = 0
    fail = 0
    seen: dict[str, str] = {}
    for item in mods:
        pkg = item["PackageId"]
        path = item["Path"]
        name = item["Name"]
        if not Path(path).is_dir():
            msg = f"SKIP missing {name} ({pkg}) path={path}"
            lines.append(msg)
            print(msg, flush=True)
            fail += 1
            continue
        safe = sanitize_mod_name_for_path(name) or sanitize_mod_name_for_path(pkg)
        if safe in seen:
            safe = f"{safe}__{sanitize_mod_name_for_path(pkg) or pkg}"
        seen[safe] = name
        out_dir = EXTRACT_OUT / safe
        out_dir.mkdir(parents=True, exist_ok=True)
        ui.print_header(f"提取: {name}")
        try:
            ret = handle_extract(
                batch_mod_dir=path,
                batch_output_dir=str(out_dir),
                batch_version=BATCH_VERSION,
            )
            if ret is None:
                fail += 1
                msg = f"FAIL empty {name}"
            else:
                ok += 1
                msg = f"OK {name} -> {out_dir}"
                manifest_mods.append(
                    {
                        "packageId": pkg,
                        "path": path,
                        "name": name,
                        "safeName": safe,
                    }
                )
        except Exception as exc:  # pylint: disable=broad-except
            fail += 1
            msg = f"FAIL {name}: {exc}"
        lines.append(msg)
        print(msg, flush=True)

    manifest = {
        "version": BATCH_VERSION,
        "mods": manifest_mods,
        "ok": ok,
        "fail": fail,
    }
    man_path = EXTRACT_OUT / "extract_manifest.json"
    man_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Manifest -> {man_path}", flush=True)

    from extract.sync_to_zh_pack import main as sync_main

    sync_rc = sync_main(
        [
            "--extract-root",
            str(EXTRACT_OUT),
            "--zh-root",
            str(ZH_ROOT),
            "--manifest",
            str(man_path),
        ]
    )
    lines.append(f"sync_rc={sync_rc} extract_ok={ok} extract_fail={fail}")
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Log -> {LOG}", flush=True)
    return 0 if sync_rc == 0 and fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
