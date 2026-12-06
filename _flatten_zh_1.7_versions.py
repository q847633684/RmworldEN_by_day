"""将 ZH/1.7 下各模组内的 1.6/1.7 版本目录扁平合并到模组根（保留 Mods/ 等非版本前缀）。"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from utils.path_utils import is_version_dir_name

ZH_1_7 = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\Vanilla-Expanded-ZH\1.7"
)


def _long(path: Path | str) -> str:
    p = str(Path(path).resolve())
    if os.name == "nt" and not p.startswith("\\\\?\\"):
        if p.startswith("\\\\"):
            return "\\\\?\\UNC\\" + p[2:]
        return "\\\\?\\" + p
    return p


def _rmtree(path: Path) -> None:
    root = _long(path)
    if not os.path.exists(root):
        return
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        for name in filenames:
            fp = os.path.join(dirpath, name)
            try:
                os.unlink(fp if fp.startswith("\\\\?\\") else _long(fp))
            except OSError:
                os.chmod(fp, 0o666)
                os.unlink(fp)
        for name in dirnames:
            os.rmdir(os.path.join(dirpath, name))
    os.rmdir(root)


def _merge_languages(src_lang: Path, dst_lang: Path) -> int:
    """把 src Languages 树合并进 dst（同名 xml 以 src 覆盖）。返回复制/覆盖文件数。"""
    n = 0
    if not src_lang.is_dir():
        return 0
    for src_file in src_lang.rglob("*"):
        if not src_file.is_file():
            continue
        rel = src_file.relative_to(src_lang)
        dst_file = dst_lang / rel
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, dst_file)
        n += 1
    return n


def flatten_mod(mod_out: Path) -> tuple[int, int]:
    """返回 (合并文件数, 删除的版本目录数)。"""
    merged = 0
    removed = 0
    version_dirs = [
        p for p in mod_out.iterdir() if p.is_dir() and is_version_dir_name(p.name)
    ]
    for ver in version_dirs:
        # 收集 Languages 目录（直接或深层）
        lang_dirs = [p for p in ver.rglob("Languages") if p.is_dir() and p.name == "Languages"]
        for src_lang in lang_dirs:
            parent = src_lang.parent
            try:
                rel_parent = parent.relative_to(ver)
            except ValueError:
                continue
            if str(rel_parent) in (".", ""):
                dst_lang = mod_out / "Languages"
            else:
                dst_lang = mod_out / rel_parent / "Languages"
            merged += _merge_languages(src_lang, dst_lang)
        _rmtree(ver)
        removed += 1
    return merged, removed


def main() -> int:
    if not ZH_1_7.is_dir():
        print(f"missing {ZH_1_7}")
        return 1
    total_files = 0
    total_vers = 0
    mods = 0
    for mod in sorted(ZH_1_7.iterdir(), key=lambda p: p.name.lower()):
        if not mod.is_dir():
            continue
        if not any(
            p.is_dir() and is_version_dir_name(p.name) for p in mod.iterdir()
        ):
            continue
        files, vers = flatten_mod(mod)
        mods += 1
        total_files += files
        total_vers += vers
        top = [p.name for p in mod.iterdir() if p.is_dir()]
        print(f"OK {mod.name}: merged_files={files} removed_ver_dirs={vers} top={top}")
    print(f"DONE mods={mods} merged_files={total_files} removed_ver_dirs={total_vers}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
