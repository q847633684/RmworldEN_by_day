"""清理 Vanilla-Expanded-ZH/1.7：只保留各模组 <v1.7> LoadFolders 对应的内容根。"""
from __future__ import annotations

import os
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.dom import minidom


def _long(path: Path | str) -> str:
    """Windows 长路径前缀，避免 MAX_PATH 导致删不干净。"""
    p = str(Path(path).resolve())
    if os.name == "nt" and not p.startswith("\\\\?\\"):
        if p.startswith("\\\\"):
            return "\\\\?\\UNC\\" + p[2:]
        return "\\\\?\\" + p
    return p


def _unlink(path: Path | str) -> None:
    target = _long(path)
    if os.path.isfile(target) or os.path.islink(target):
        os.unlink(target)


def _rmtree(path: Path) -> None:
    """自底向上删除，全程使用 \\\\?\\ 长路径。"""
    root = _long(path)
    if not os.path.exists(root):
        return

    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        for name in filenames:
            fp = os.path.join(dirpath, name)
            try:
                os.unlink(fp if fp.startswith("\\\\?\\") else _long(fp))
            except OSError:
                try:
                    os.chmod(fp, 0o666)
                    os.unlink(fp)
                except OSError as exc:
                    raise RuntimeError(f"cannot unlink {fp}: {exc}") from exc
        for name in dirnames:
            dp = os.path.join(dirpath, name)
            try:
                os.rmdir(dp)
            except OSError as exc:
                raise RuntimeError(f"cannot rmdir {dp}: {exc}") from exc
    os.rmdir(root)

from extract.batch_extract import DEFAULT_WORKSHOP_CONTENT, scan_vanilla_mods
from extract.workflow.manager import (
    _parse_load_folders_from_mod,
    generate_total_load_folders_xml,
)
from utils.path_utils import strip_version_dir_segments
from utils.rimworld_about import (
    get_package_id_from_about,
    sanitize_mod_name_for_path,
)

BATCH_VERSION = "1.7"
ZH_PACK = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\Vanilla-Expanded-ZH"
)
OUTPUT_BASE = ZH_PACK / BATCH_VERSION

# 提取产物，不属于汉化包内容
CSV_SUFFIXES = ("_extracted.csv",)
CSV_NAMES = {
    "total_translations.csv",
    "total_translations_zh.csv",
}


def _norm(p: str) -> str:
    return (p or "").strip().replace("\\", "/").strip("/")


def _allowed_roots(ordered_paths: list[str]) -> set[str]:
    """扁平内容根：剥掉 1.6/1.7 后的相对路径；空字符串表示模组根 Languages。"""
    roots: set[str] = set()
    if not ordered_paths:
        roots.add("")
        return roots
    for p in ordered_paths:
        n = _norm(p)
        if n in ("", ".", "/"):
            roots.add("")
        else:
            roots.add(strip_version_dir_segments(n))
    return roots


def _is_allowed_rel(rel: str, roots: set[str]) -> bool:
    """rel 是否等于某内容根、位于某内容根之下、或是某内容根的祖先（需保留中间目录）。"""
    rel_n = _norm(rel)
    for root in roots:
        if root == "":
            # 模组根：只允许根下的 Languages（及其子路径），不允许其它顶层版本目录冒充
            if rel_n == "Languages" or rel_n.startswith("Languages/"):
                return True
            continue
        if rel_n == root or rel_n.startswith(root + "/"):
            return True
        # 祖先：如允许 1.7/Mods/Royalty 时需保留 1.7、1.7/Mods
        if root.startswith(rel_n + "/"):
            return True
    return False


def _prune_mod_dir(mod_out: Path, roots: set[str]) -> list[str]:
    """删除不在允许内容根内的目录/文件；返回删除相对路径列表。"""
    deleted: list[str] = []
    if not mod_out.is_dir():
        return deleted

    # 自底向上：先收集全部路径
    all_paths = sorted(
        mod_out.rglob("*"),
        key=lambda p: len(p.parts),
        reverse=True,
    )
    for path in all_paths:
        try:
            rel = str(path.relative_to(mod_out)).replace("\\", "/")
        except ValueError:
            continue
        # 提取 CSV 一律删
        try:
            if path.is_file() and (
                path.name.endswith(CSV_SUFFIXES) or path.name in CSV_NAMES
            ):
                _unlink(path)
                deleted.append(rel)
                continue
            if path.is_dir():
                if not path.exists():
                    continue
                if not _is_allowed_rel(rel, roots):
                    _rmtree(path)
                    deleted.append(rel + "/")
            elif path.is_file():
                parent_rel = str(path.parent.relative_to(mod_out)).replace(
                    "\\", "/"
                )
                if parent_rel == ".":
                    parent_rel = ""
                if parent_rel == "":
                    if path.name not in ("LoadFolders.xml",) and not _is_allowed_rel(
                        path.name, roots
                    ):
                        _unlink(path)
                        deleted.append(rel)
                elif not _is_allowed_rel(parent_rel, roots) and not _is_allowed_rel(
                    rel, roots
                ):
                    _unlink(path)
                    deleted.append(rel)
        except OSError as exc:
            print(f"  warn delete {rel}: {exc}")

    # 再扫一遍顶层：不在允许集合的顶层目录
    if mod_out.is_dir():
        for child in list(mod_out.iterdir()):
            name = child.name
            if name == "Languages":
                if "" not in roots:
                    try:
                        _rmtree(child)
                        deleted.append("Languages/")
                    except OSError as exc:
                        print(f"  warn delete Languages: {exc}")
                continue
            keep = False
            for root in roots:
                if root == name or root.startswith(name + "/"):
                    keep = True
                    break
            if not keep and child.is_dir():
                try:
                    _rmtree(child)
                    deleted.append(name + "/")
                except OSError as exc:
                    print(f"  warn delete {name}: {exc}")
            elif not keep and child.is_file() and child.name not in (
                "LoadFolders.xml",
            ):
                try:
                    _unlink(child)
                    deleted.append(name)
                except OSError as exc:
                    print(f"  warn delete {name}: {exc}")

    return deleted


def _write_pack_root_load_folders(total_entries: list) -> Path:
    root = ET.Element("loadFolders")
    ver = ET.SubElement(root, f"v{BATCH_VERSION}")
    for out_path, attrs, comment in total_entries:
        if comment:
            ver.append(
                ET.Comment(
                    comment.replace("<!--", "").replace("-->", "").strip()
                )
            )
        li = ET.SubElement(ver, "li")
        for k, v in (attrs or {}).items():
            if v:
                li.set(k, v)
        path_norm = _norm(out_path)
        li.text = f"{BATCH_VERSION}/{path_norm}" if path_norm else BATCH_VERSION
    rough = ET.tostring(root, encoding="utf-8")
    pretty = minidom.parseString(rough).toprettyxml(indent="  ", encoding="utf-8")
    out = ZH_PACK / "LoadFolders.xml"
    out.write_bytes(pretty)
    return out


def main() -> int:
    vanilla_list = scan_vanilla_mods(DEFAULT_WORKSHOP_CONTENT)
    seen_safe: dict[str, str] = {}
    name_to_mod: dict[str, tuple[str, str]] = {}
    for mod_dir, mod_name in vanilla_list:
        safe = sanitize_mod_name_for_path(mod_name) or Path(mod_dir).name
        if safe in seen_safe:
            pkg = get_package_id_from_about(mod_dir) or Path(mod_dir).name
            safe = f"{safe}__{sanitize_mod_name_for_path(pkg) or pkg}"
        seen_safe[safe] = mod_name
        name_to_mod[safe] = (mod_dir, mod_name)

    if not OUTPUT_BASE.is_dir():
        print(f"missing: {OUTPUT_BASE}")
        return 1

    # 清掉版本槽根部的提取 CSV
    for name in CSV_NAMES:
        p = OUTPUT_BASE / name
        if p.is_file():
            p.unlink()
            print(f"del {p.name}")

    total_deleted = 0
    cleaned_mods = 0
    unmatched: list[str] = []
    success_list: list[tuple[str, str, str]] = []

    for child in sorted(OUTPUT_BASE.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir():
            continue
        safe = child.name
        if safe not in name_to_mod:
            unmatched.append(safe)
            continue
        mod_dir, mod_name = name_to_mod[safe]
        _attrs, ordered = _parse_load_folders_from_mod(mod_dir, BATCH_VERSION)
        roots = _allowed_roots(ordered)
        deleted = _prune_mod_dir(child, roots)
        cleaned_mods += 1
        total_deleted += len(deleted)
        success_list.append((mod_dir, mod_name, safe))
        top = sorted(
            p.name for p in child.iterdir() if p.is_dir()
        ) if child.exists() else []
        print(
            f"OK {safe}: roots={sorted(roots) or ['<root>']} "
            f"top={top} deleted={len(deleted)}"
        )

    # 重建 LoadFolders（只写磁盘上仍存在的内容根）
    total_entries: list = []
    for mod_dir, mod_name, safe_name in success_list:
        package_id = get_package_id_from_about(mod_dir)
        li_attrs, ordered_paths = _parse_load_folders_from_mod(
            mod_dir, BATCH_VERSION
        )
        comment_first = f"<!-- {mod_name} -->"
        if not ordered_paths:
            attrs = {"IfModActive": package_id} if package_id else {}
            total_entries.append((safe_name, attrs, comment_first))
            continue
        seen_out: set[str] = set()
        first_kept = True
        for path in ordered_paths:
            path_norm = _norm(path)
            if path_norm in ("", ".", "/"):
                flat = ""
            else:
                flat = strip_version_dir_segments(path_norm)
            out_path = safe_name if not flat else f"{safe_name}/{flat}"
            disk = (
                OUTPUT_BASE / safe_name
                if not flat
                else OUTPUT_BASE / safe_name / Path(*flat.split("/"))
            )
            if out_path in seen_out:
                continue
            if not disk.exists() or not (disk / "Languages").is_dir():
                continue
            seen_out.add(out_path)
            attrs = dict(li_attrs.get(path, {})) or dict(li_attrs.get(path_norm, {}))
            if not attrs and package_id:
                attrs = {"IfModActive": package_id}
            total_entries.append(
                (out_path, attrs, comment_first if first_kept else None)
            )
            first_kept = False

    xml_slot = generate_total_load_folders_xml(
        str(OUTPUT_BASE), BATCH_VERSION, total_entries
    )
    xml_root = _write_pack_root_load_folders(total_entries)
    print(f"LoadFolders slot -> {xml_slot}")
    print(f"LoadFolders root -> {xml_root}")
    print(
        f"DONE cleaned_mods={cleaned_mods} deleted_entries={total_deleted} "
        f"unmatched={len(unmatched)}"
    )
    for u in unmatched:
        print(f"  unmatched: {u}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
