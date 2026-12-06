"""提取启用列表中的 RJW 相关模组，直接合并进 rjw-zh（保留中文、删除过时 key）。"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Optional, Tuple

from extract.sync_to_zh_pack import PACKAGE_TO_ZH_FOLDER
from utils.rimworld_about import sanitize_mod_name_for_path

ENABLED = Path(r"C:\Users\21061\Desktop\RmworldEN_by_day\_enabled_rjw_mods.json")
EXTRACT_OUT = Path(r"C:\Users\21061\Desktop\rjw_extract_out_1.6")
ZH_ROOT = Path(r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\rjw-zh")
BATCH_VERSION = "1.6"
LOG = Path(r"C:\Users\21061\Desktop\RmworldEN_by_day\logs\rjw_extract_to_zh.log")
MAX_WORKERS = 4


def _extract_one(args: Tuple[str, str, str, str, str]) -> Tuple[str, str, bool, Optional[str]]:
    """worker: (mod_dir, out_dir, version, name, pkg) -> (name, pkg, ok, err)."""
    mod_dir, out_dir, version, name, pkg = args
    try:
        from extract.workflow.handler import handle_extract

        Path(out_dir).mkdir(parents=True, exist_ok=True)
        ret = handle_extract(
            batch_mod_dir=mod_dir,
            batch_output_dir=out_dir,
            batch_version=version,
        )
        if ret is None:
            return (name, pkg, False, "提取返回 None")
        return (name, pkg, True, None)
    except Exception as exc:  # pylint: disable=broad-except
        return (name, pkg, False, str(exc))


def main() -> int:
    mods = json.loads(ENABLED.read_text(encoding="utf-8"))
    EXTRACT_OUT.mkdir(parents=True, exist_ok=True)
    lines = [
        f"mods={len(mods)} zh={ZH_ROOT} version={BATCH_VERSION} workers={MAX_WORKERS}",
        "mode=merge-into-zh (preserve ZH, delete outdated)",
    ]
    print(lines[-1], flush=True)
    print(lines[0], flush=True)

    tasks = []
    for item in mods:
        pkg = item["PackageId"]
        path = item["Path"]
        name = item["Name"]
        if not Path(path).is_dir():
            msg = f"SKIP missing {name} ({pkg})"
            lines.append(msg)
            print(msg, flush=True)
            continue
        rel = PACKAGE_TO_ZH_FOLDER.get(pkg)
        # Stub 常复用正版 PackageId（如 vegapnk.cumpilation），禁止写入正版汉化目录
        path_l = path.lower().replace("\\", "/")
        name_l = (name or "").lower()
        is_stub = ("stub" in path_l) or ("stub" in name_l) or ("/milkcum.stub." in path_l)
        if is_stub and rel in ("1.6/Cumpilation", "1.6/equalmilking"):
            safe = sanitize_mod_name_for_path(name) or sanitize_mod_name_for_path(pkg)
            rel = f"{BATCH_VERSION}/{safe}"
            msg = f"WARN stub {pkg} diverted → {rel} (avoid overwriting real pack)"
            lines.append(msg)
            print(msg, flush=True)
        elif not rel:
            safe = sanitize_mod_name_for_path(name) or sanitize_mod_name_for_path(pkg)
            rel = f"{BATCH_VERSION}/{safe}"
            msg = f"WARN no map for {pkg}, use {rel}"
            lines.append(msg)
            print(msg, flush=True)
        zh_out = ZH_ROOT / rel
        # 同时保留一份提取快照便于对照
        snap = EXTRACT_OUT / (sanitize_mod_name_for_path(name) or Path(path).name)
        tasks.append((path, str(zh_out), BATCH_VERSION, name, pkg, str(snap)))

    # 先写入 zh；快照另跑成本高，本次只写 zh
    work = [(a, b, c, d, e) for a, b, c, d, e, _snap in tasks]

    ok = 0
    fail = 0
    failed_rows = []
    with ProcessPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futs = {ex.submit(_extract_one, t): t for t in work}
        done = 0
        for fut in as_completed(futs):
            name, pkg, success, err = fut.result()
            done += 1
            if success:
                ok += 1
                msg = f"[{done}/{len(work)}] OK {name}"
            else:
                fail += 1
                failed_rows.append((name, pkg, err or "unknown"))
                msg = f"[{done}/{len(work)}] FAIL {name}: {err}"
            lines.append(msg)
            print(msg, flush=True)

    lines.append(f"done ok={ok} fail={fail}")
    print(lines[-1], flush=True)
    for name, pkg, err in failed_rows:
        print(f"  FAIL detail: {name} ({pkg}): {err}", flush=True)

    # 抽样检查主包 Keyed 是否仍为中文
    sample = (
        ZH_ROOT
        / "1.6"
        / "RJW"
        / "Languages"
        / "ChineseSimplified"
        / "Keyed"
        / "RimJobWorldKeys.xml"
    )
    if sample.is_file():
        text = sample.read_text(encoding="utf-8", errors="ignore")
        cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
        lines.append(f"sample RimJobWorldKeys.xml cjk={cjk}")
        print(lines[-1], flush=True)

    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Log -> {LOG}", flush=True)
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
