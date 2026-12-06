"""清理 ZH/1.7：按源模组内容根，去掉无 Defs/英文 DI 的输出根上的 DefInjected（或整棵空 Languages）。"""
from __future__ import annotations

import shutil
from pathlib import Path

from extract.batch_extract import DEFAULT_WORKSHOP_CONTENT, scan_vanilla_mods
from extract.workflow.manager import (
    _parse_load_folders_from_mod,
    inspect_content_root_sources,
)
from utils.rimworld_about import (
    get_package_id_from_about,
    sanitize_mod_name_for_path,
)
from user_config import UserConfigManager

BATCH_VERSION = "1.7"
ZH_PACK = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\Vanilla-Expanded-ZH"
)
OUTPUT_BASE = ZH_PACK / BATCH_VERSION


def _norm(p: str) -> str:
    return (p or "").strip().replace("\\", "/").strip("/")


def main() -> int:
    config = UserConfigManager.get_instance()
    en = config.language_config.get_value("en_language", "English")
    cn = config.language_config.get_default_cn_language()
    di_name = config.language_config.get_value("definjected_dir", "DefInjected")
    keyed_name = config.language_config.get_value("keyed_dir", "Keyed")

    vanilla_list = scan_vanilla_mods(DEFAULT_WORKSHOP_CONTENT)
    seen: dict[str, str] = {}
    name_to_mod: dict[str, tuple[str, str]] = {}
    for mod_dir, mod_name in vanilla_list:
        safe = sanitize_mod_name_for_path(mod_name) or Path(mod_dir).name
        if safe in seen:
            pkg = get_package_id_from_about(mod_dir) or Path(mod_dir).name
            safe = f"{safe}__{sanitize_mod_name_for_path(pkg) or pkg}"
        seen[safe] = mod_name
        name_to_mod[safe] = (mod_dir, mod_name)

    pruned_di = 0
    removed_lang = 0
    for safe, (mod_dir, mod_name) in sorted(name_to_mod.items()):
        mod_out = OUTPUT_BASE / safe
        if not mod_out.is_dir():
            continue
        _attrs, ordered = _parse_load_folders_from_mod(mod_dir, BATCH_VERSION)
        paths = ordered or ["/"]
        for path in paths:
            path_norm = _norm(path)
            if path_norm in ("", ".", "/"):
                src = Path(mod_dir)
                out = mod_out
                label = "/"
            else:
                src = Path(mod_dir) / Path(*path_norm.split("/"))
                out = mod_out / Path(*path_norm.split("/"))
                label = path_norm
            if not src.is_dir() or not out.is_dir():
                continue
            kinds = inspect_content_root_sources(str(src), en)
            if kinds["defs"] or kinds["definjected"]:
                continue
            # 源无 Defs/英文 DI：删输出 DefInjected；若也无 Keyed 且输出无 Keyed，删整棵 Languages
            lang_dir = out / "Languages" / cn
            di_dir = lang_dir / di_name
            keyed_dir = lang_dir / keyed_name
            if di_dir.is_dir():
                shutil.rmtree(di_dir, ignore_errors=True)
                pruned_di += 1
                print(f"prune DI {safe} @ {label}")
            has_keyed_out = keyed_dir.is_dir() and any(keyed_dir.rglob("*.xml"))
            if not kinds["keyed"] and not has_keyed_out:
                lang_root = out / "Languages"
                if lang_root.is_dir():
                    shutil.rmtree(lang_root, ignore_errors=True)
                    removed_lang += 1
                    print(f"remove Languages {safe} @ {label}")
            elif lang_dir.is_dir() and not any(lang_dir.rglob("*.xml")):
                # DefInjected 删光且无 Keyed 文件
                parent = out / "Languages"
                if parent.is_dir():
                    shutil.rmtree(parent, ignore_errors=True)
                    removed_lang += 1
                    print(f"remove empty Languages {safe} @ {label}")

    print(f"DONE pruned_di={pruned_di} removed_lang_trees={removed_lang}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
