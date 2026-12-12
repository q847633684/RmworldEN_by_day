"""
LoadFolders 整合包（如 rjw-zh）的结构工具：

- parse_load_folders：解析根 LoadFolders.xml（版本块 → 内容根列表）
- derive_zh_folder：按 LoadFolders 推导 packageId 在汉化包中的模组目录（供 sync 使用）
- audit_pack：缺失路径、未加载的语言树（死副本）、根目录 Languages、同相对路径文件冲突、
  跨内容根异义键、同步映射漂移、collision_map 状态
- resolve_filename_collisions：在各内容根内把冲突文件改成唯一名，并记录 collision_map.json
- load_collision_lookup / map_collision_target：sync 落盘时把英文源原名映射到改名后的文件

同一版本块内的所有内容根按「可能同时激活」处理（保守）。
只处理 Keyed 与 DefInjected：Strings 文件由路径引用，不能改名。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

DEFAULT_LANGUAGE = "ChineseSimplified"
COLLISION_MAP_NAME = "collision_map.json"
SCAN_SUBDIRS = ("Keyed", "DefInjected")
IGNORED_DIRS = {".git", ".git-rewrite", ".vs", ".vscode", "__pycache__"}
VERSION_SEG = re.compile(r"^v?\d+\.\d+$", re.IGNORECASE)
SLUG_UNSAFE = re.compile(r"[^A-Za-z0-9_\-.]+")
MAX_LISTED = 100


@dataclass
class LoadEntry:
    version: str
    path: str
    if_mod_active: List[str] = field(default_factory=list)
    if_mod_not_active: List[str] = field(default_factory=list)

    @property
    def segments(self) -> List[str]:
        return [s for s in self.path.split("/") if s]


def _norm_path(text: str) -> str:
    return (text or "").strip().replace("\\", "/").strip("/")


def _split_ids(value: Optional[str]) -> List[str]:
    return [p.strip() for p in (value or "").split(",") if p.strip()]


def _version_key(ver: str) -> Tuple[int, ...]:
    try:
        return tuple(int(x) for x in ver.split("."))
    except ValueError:
        return (0,)


def parse_load_folders(root: Path) -> Dict[str, List[LoadEntry]]:
    """返回 {"1.6": [LoadEntry...], "1.7": [...]}；无 LoadFolders.xml 时返回空 dict。"""
    lf = Path(root) / "LoadFolders.xml"
    if not lf.is_file():
        return {}
    tree = ET.parse(lf)
    out: Dict[str, List[LoadEntry]] = {}
    for block in tree.getroot():
        if not isinstance(block.tag, str):
            continue
        ver = block.tag[1:] if block.tag.lower().startswith("v") else block.tag
        entries: List[LoadEntry] = []
        for li in block:
            if not isinstance(li.tag, str) or li.tag != "li":
                continue
            entries.append(LoadEntry(
                version=ver,
                path=_norm_path(li.text or ""),
                if_mod_active=_split_ids(li.get("IfModActive")),
                if_mod_not_active=_split_ids(li.get("IfModNotActive")),
            ))
        out[ver] = entries
    return out


def sorted_versions(load_folders: Dict[str, List[LoadEntry]], newest_first: bool = True) -> List[str]:
    return sorted(load_folders, key=_version_key, reverse=newest_first)


def derive_zh_folder(package_id: str, load_folders: Dict[str, List[LoadEntry]]) -> Optional[str]:
    """
    推导 packageId 在汉化包内的模组目录（形如 1.7/rjw-genes）。

    从最新版本块开始：优先该 packageId 自己的两段路径条目；否则取其嵌套条目的前两段，
    但若那个模组目录已被别的 packageId 以两段路径占有（即它只是别人的兼容子目录），则不采用。
    """
    pkg = package_id.lower()
    owners: Dict[str, Set[str]] = defaultdict(set)
    for entries in load_folders.values():
        for e in entries:
            if len(e.segments) == 2:
                for p in e.if_mod_active:
                    owners[e.path.lower()].add(p.lower())

    for ver in sorted_versions(load_folders):
        cands = [e for e in load_folders[ver] if pkg in (p.lower() for p in e.if_mod_active)]
        own = [e.path for e in cands if len(e.segments) == 2]
        if own:
            return own[0]
        for e in sorted(cands, key=lambda x: len(x.segments)):
            if len(e.segments) < 2:
                continue
            mod_root = "/".join(e.segments[:2])
            if not (owners.get(mod_root.lower(), set()) - {pkg}):
                return mod_root
    return None


def _loose_key(content_root: str) -> str:
    """模组目录（前两段）+ 去掉其后版本号段的路径，用于匹配 1.6/X/Ideology 与 1.6/X/1.6/Ideology。"""
    segs = [s for s in content_root.split("/") if s]
    head, tail = segs[:2], [s for s in segs[2:] if not VERSION_SEG.match(s)]
    return "/".join(head + tail).lower()


def build_loaded_index(load_folders: Dict[str, List[LoadEntry]]) -> Dict[str, str]:
    """宽松键 → LoadFolders 中的真实内容根（新版本块优先）。"""
    index: Dict[str, str] = {}
    for ver in sorted_versions(load_folders):
        for e in load_folders[ver]:
            index.setdefault(_loose_key(e.path), e.path)
    return index


def loaded_counterpart(content_root: str, loaded_index: Dict[str, str]) -> Optional[str]:
    """content_root 本身被加载则返回自身；否则返回版本号段不同的已加载内容根；都没有返回 None。"""
    exact = {v.lower(): v for v in loaded_index.values()}
    if content_root.lower() in exact:
        return exact[content_root.lower()]
    return loaded_index.get(_loose_key(content_root))


def redirect_to_loaded(dst: Path, zh_root: Path, loaded_index: Dict[str, str]) -> Path:
    """sync 目标若落在未加载的内容根（如剥掉了版本号段），改写到对应的已加载内容根。"""
    if not loaded_index:
        return dst
    try:
        parts = list(dst.relative_to(zh_root).parts)
    except ValueError:
        return dst
    idx = next((i for i, p in enumerate(parts) if p.lower() == "languages"), None)
    if idx is None:
        return dst
    content_root = "/".join(parts[:idx])
    target = loaded_counterpart(content_root, loaded_index)
    if not target or target.lower() == content_root.lower():
        return dst
    return zh_root.joinpath(*target.split("/"), *parts[idx:])


def _lang_dir(root: Path, content_root: str, language: str) -> Path:
    base = root.joinpath(*content_root.split("/")) if content_root else root
    return base / "Languages" / language


def _rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _read_keys(path: Path) -> Dict[str, str]:
    try:
        tree = ET.parse(path)
    except (ET.ParseError, OSError):
        return {}
    out: Dict[str, str] = {}
    for child in tree.getroot():
        if not isinstance(child.tag, str):
            continue
        if len(child):
            value = "|".join((li.text or "").strip() for li in child)
        else:
            value = (child.text or "").strip()
        out[child.tag] = value
    return out


def _loaded_roots(root: Path, entries: List[LoadEntry], language: str) -> List[Tuple[str, Path]]:
    """去重后的 (内容根, 语言目录)，只保留磁盘上存在语言目录的。"""
    seen: Set[str] = set()
    out: List[Tuple[str, Path]] = []
    for e in entries:
        ld = _lang_dir(root, e.path, language)
        key = str(ld).lower()
        if key in seen or not ld.is_dir():
            continue
        seen.add(key)
        out.append((e.path, ld))
    return out


def _iter_lang_files(lang_dir: Path):
    for sub in SCAN_SUBDIRS:
        d = lang_dir / sub
        if d.is_dir():
            for f in sorted(d.rglob("*.xml")):
                if f.is_file():
                    yield f


def _find_collision_groups(
    root: Path, load_folders: Dict[str, List[LoadEntry]], language: str
) -> List[Dict[str, Any]]:
    groups_out: List[Dict[str, Any]] = []
    for ver in sorted_versions(load_folders, newest_first=False):
        groups: Dict[str, List[Tuple[str, Path, str]]] = defaultdict(list)
        for content_root, ld in _loaded_roots(root, load_folders[ver], language):
            for f in _iter_lang_files(ld):
                rel = f.relative_to(ld).as_posix()
                groups[rel.lower()].append((content_root, f, rel))
        for members in groups.values():
            if len(members) < 2:
                continue
            key_sets = [set(_read_keys(f)) for _, f, _ in members]
            counts: Dict[str, int] = defaultdict(int)
            for ks in key_sets:
                for k in ks:
                    counts[k] += 1
            shared = sorted(k for k, n in counts.items() if n > 1)
            groups_out.append({
                "version": ver,
                "rel": members[0][2],
                "files": [
                    {"content_root": cr, "file": _rel(f, root), "key_count": len(ks)}
                    for (cr, f, _), ks in zip(members, key_sets)
                ],
                "shared_keys_count": len(shared),
                "shared_keys": shared[:20],
            })
    return groups_out


def _find_conflicting_keys(
    root: Path, load_folders: Dict[str, List[LoadEntry]], language: str
) -> List[Dict[str, Any]]:
    seen: Set[Tuple[str, Tuple[Tuple[str, str], ...]]] = set()
    out: List[Dict[str, Any]] = []
    for ver in sorted_versions(load_folders, newest_first=False):
        by_key: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
        for _, ld in _loaded_roots(root, load_folders[ver], language):
            keyed = ld / "Keyed"
            if not keyed.is_dir():
                continue
            for f in sorted(keyed.rglob("*.xml")):
                for k, v in _read_keys(f).items():
                    by_key[k].append((_rel(f, root), v))
        for k, items in sorted(by_key.items()):
            if len({v for _, v in items}) < 2:
                continue
            sig = (k, tuple(sorted(items)))
            if sig in seen:
                continue
            seen.add(sig)
            out.append({
                "version": ver,
                "key": k,
                "values": [{"file": f, "value": v[:200]} for f, v in items],
            })
    return out


def _all_lang_dirs(root: Path, language: str) -> List[Path]:
    found: List[Path] = []
    for dirpath, dirnames, _ in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS]
        if Path(dirpath).name == "Languages":
            ld = Path(dirpath) / language
            if ld.is_dir():
                found.append(ld)
            dirnames[:] = []
    return sorted(found)


def _count_xml(d: Path) -> int:
    return sum(1 for _ in d.rglob("*.xml"))


# ---------------------------------------------------------------------------
# collision_map.json
# ---------------------------------------------------------------------------


def load_collision_map(root: Path) -> Dict[str, Any]:
    p = Path(root) / COLLISION_MAP_NAME
    if not p.is_file():
        return {"version": 1, "entries": []}
    data = json.loads(p.read_text(encoding="utf-8"))
    data.setdefault("entries", [])
    return data


def save_collision_map(root: Path, data: Dict[str, Any]) -> Path:
    p = Path(root) / COLLISION_MAP_NAME
    data["entries"] = sorted(data["entries"], key=lambda e: (e["content_root"].lower(), e["original"].lower()))
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return p


def load_collision_lookup(root: Path) -> Dict[Tuple[str, str, str], str]:
    """(content_root, language, original_rel)（均小写）→ renamed_rel"""
    data = load_collision_map(root)
    out: Dict[Tuple[str, str, str], str] = {}
    for e in data["entries"]:
        lang = e.get("language", DEFAULT_LANGUAGE)
        out[(e["content_root"].lower(), lang.lower(), e["original"].lower())] = e["renamed"]
    return out


def map_collision_target(dst: Path, zh_root: Path, lookup: Dict[Tuple[str, str, str], str]) -> Path:
    """把 sync 计算出的原名目标路径映射为 collision_map 中的改名路径（无映射则原样返回）。"""
    if not lookup:
        return dst
    try:
        parts = list(dst.relative_to(zh_root).parts)
    except ValueError:
        return dst
    idx = next((i for i, p in enumerate(parts) if p.lower() == "languages"), None)
    if idx is None or idx + 2 > len(parts) - 1:
        return dst
    content_root = "/".join(parts[:idx])
    lang = parts[idx + 1]
    rel = "/".join(parts[idx + 2:])
    renamed = lookup.get((content_root.lower(), lang.lower(), rel.lower()))
    if not renamed:
        return dst
    return zh_root.joinpath(*parts[: idx + 2], *renamed.split("/"))


def _collision_map_issues(root: Path, language: str) -> List[Dict[str, str]]:
    issues: List[Dict[str, str]] = []
    for e in load_collision_map(root)["entries"]:
        lang = e.get("language", language)
        ld = _lang_dir(root, e["content_root"], lang)
        orig = ld.joinpath(*e["original"].split("/"))
        ren = ld.joinpath(*e["renamed"].split("/"))
        if orig.is_file() and ren.is_file():
            issues.append({"content_root": e["content_root"], "original": e["original"], "issue": "both_exist"})
        elif not ren.is_file():
            issues.append({"content_root": e["content_root"], "renamed": e["renamed"], "issue": "renamed_missing"})
    return issues


# ---------------------------------------------------------------------------
# audit
# ---------------------------------------------------------------------------


def audit_pack(root_dir: str, language: str = DEFAULT_LANGUAGE) -> Dict[str, Any]:
    root = Path(root_dir)
    load_folders = parse_load_folders(root)
    if not load_folders:
        return {
            "ok": False,
            "load_folders": False,
            "error": f"未找到 LoadFolders.xml: {root / 'LoadFolders.xml'}",
        }

    missing: List[Dict[str, str]] = []
    without_lang: List[Dict[str, str]] = []
    loaded_lang_dirs: Set[str] = set()
    for ver, entries in load_folders.items():
        for e in entries:
            base = root.joinpath(*e.segments) if e.segments else root
            if not base.is_dir():
                missing.append({"version": ver, "path": e.path})
                continue
            ld = _lang_dir(root, e.path, language)
            if ld.is_dir():
                loaded_lang_dirs.add(str(ld.resolve()).lower())
            else:
                without_lang.append({"version": ver, "path": e.path})

    root_lang = root / "Languages" / language
    loaded_index = build_loaded_index(load_folders)
    orphans: List[Dict[str, Any]] = []
    for ld in _all_lang_dirs(root, language):
        if str(ld.resolve()).lower() in loaded_lang_dirs:
            continue
        content_root = _rel(ld.parent.parent, root) if ld.parent.parent != root else ""
        counterpart = loaded_counterpart(content_root, loaded_index) if content_root else None
        orphans.append({
            "path": _rel(ld, root),
            "content_root": content_root,
            "xml_files": _count_xml(ld),
            "pack_root": ld.resolve() == root_lang.resolve(),
            "loaded_counterpart": counterpart,
        })

    collisions = _find_collision_groups(root, load_folders, language)
    conflicts = _find_conflicting_keys(root, load_folders, language)
    map_issues = _collision_map_issues(root, language)

    drift: List[Dict[str, Optional[str]]] = []
    try:
        from extract.sync_to_zh_pack import PACKAGE_TO_ZH_FOLDER
    except ImportError:
        PACKAGE_TO_ZH_FOLDER = {}
    for pkg, legacy in sorted(PACKAGE_TO_ZH_FOLDER.items()):
        derived = derive_zh_folder(pkg, load_folders)
        if derived is None or derived.lower() != legacy.lower():
            drift.append({"packageId": pkg, "legacy_map": legacy, "load_folders": derived})

    root_present = root_lang.is_dir() and str(root_lang.resolve()).lower() not in loaded_lang_dirs
    ok = not missing and not orphans and not collisions and not map_issues
    return {
        "ok": ok,
        "load_folders": True,
        "language": language,
        "versions": sorted_versions(load_folders, newest_first=False),
        "loaded_entry_count": sum(len(v) for v in load_folders.values()),
        "missing_on_disk": missing,
        "loaded_without_translation": without_lang,
        "orphan_lang_trees": orphans,
        "root_languages_present": root_present,
        "same_rel_path_collision_count": len(collisions),
        "same_rel_path_collisions": collisions[:MAX_LISTED],
        "conflicting_keys_count": len(conflicts),
        "conflicting_keys": conflicts[:MAX_LISTED],
        "sync_map_drift": drift,
        "collision_map_issues": map_issues,
    }


# ---------------------------------------------------------------------------
# merge orphan tree into loaded tree
# ---------------------------------------------------------------------------


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text or "")


def merge_lang_tree(
    root_dir: str,
    from_root: str,
    to_root: str,
    language: str = DEFAULT_LANGUAGE,
    apply: bool = False,
    delete_source: bool = True,
) -> Dict[str, Any]:
    """
    把未加载内容根的语言树合并进已加载内容根：
    - 目标没有的文件：整份复制
    - 目标已有的文件：按 key 并集，目标已有中文优先（双方中文不同记为 conflicts，保留目标）
    - 然后清理目标 DefInjected 下的旧聚合 <DefType>.xml（中文迁入按源文件拆分的新文件）
    - delete_source=True 时删除源语言树，并清理变空的上级目录（不越过模组目录）
    apply=False 只返回计划。
    """
    from extract.sync_to_zh_pack import merge_file, resolve_aggregated_definjected_tree
    from extract.utils.language_xml_io import parse_language_xml_entries

    root = Path(root_dir)
    src_ld = _lang_dir(root, _norm_path(from_root), language)
    dst_ld = _lang_dir(root, _norm_path(to_root), language)
    if not src_ld.is_dir():
        return {"ok": False, "error": f"源语言目录不存在: {src_ld}"}
    if src_ld.resolve() == dst_ld.resolve():
        return {"ok": False, "error": "源与目标相同"}

    copies: List[str] = []
    merges: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, str]] = []
    for f in sorted(src_ld.rglob("*.xml")):
        rel = f.relative_to(src_ld).as_posix()
        target = dst_ld.joinpath(*rel.split("/"))
        if not target.is_file():
            copies.append(rel)
            continue
        src_map = parse_language_xml_entries(f)
        dst_map = parse_language_xml_entries(target)
        added = [k for k in src_map if k not in dst_map]
        filled = [
            k for k in src_map
            if k in dst_map and not _has_cjk(dst_map[k][0]) and _has_cjk(src_map[k][0])
        ]
        for k in src_map:
            if k in dst_map and _has_cjk(dst_map[k][0]) and _has_cjk(src_map[k][0]) \
                    and dst_map[k][0].strip() != src_map[k][0].strip():
                conflicts.append({
                    "file": rel, "key": k,
                    "kept_target": dst_map[k][0][:200], "dropped_source": src_map[k][0][:200],
                })
        merges.append({"file": rel, "added_keys": len(added), "filled_keys": len(filled)})

    resolved: Dict[str, int] = {}
    deleted: List[str] = []
    if apply:
        for rel in copies:
            target = dst_ld.joinpath(*rel.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_ld.joinpath(*rel.split("/")), target)
        for m in merges:
            merge_file(src_ld.joinpath(*m["file"].split("/")), dst_ld.joinpath(*m["file"].split("/")))
        resolved = resolve_aggregated_definjected_tree(dst_ld)
        if delete_source:
            shutil.rmtree(src_ld)
            deleted.append(_rel(src_ld, root))
            stop_depth = 2
            parent = src_ld.parent
            while parent != root and len(parent.relative_to(root).parts) > stop_depth:
                if any(parent.iterdir()):
                    break
                parent.rmdir()
                deleted.append(_rel(parent, root))
                parent = parent.parent

    return {
        "ok": True,
        "mode": "apply" if apply else "dry-run",
        "from": _rel(src_ld, root),
        "to": _rel(dst_ld, root),
        "copy_files": copies,
        "merge_files": merges,
        "conflict_count": len(conflicts),
        "conflicts": conflicts[:MAX_LISTED],
        "resolved_aggregated": resolved,
        "deleted": deleted,
    }


# ---------------------------------------------------------------------------
# resolve collisions
# ---------------------------------------------------------------------------


def _slug(content_root: str, keep_versions: bool) -> str:
    segs = [s for s in content_root.split("/") if s]
    if not keep_versions:
        segs = [s for s in segs if not VERSION_SEG.match(s)] or segs
    return SLUG_UNSAFE.sub("_", "-".join(segs)).strip("_") or "root"


def resolve_filename_collisions(
    root_dir: str, language: str = DEFAULT_LANGUAGE, apply: bool = False
) -> Dict[str, Any]:
    """
    把同版本块内同相对路径的冲突文件改名为 <stem>__<slug><ext>（slug 取内容根去掉版本号段）。
    apply=False 只给出计划；apply=True 改名并合并写入 <root>/collision_map.json。
    """
    root = Path(root_dir)
    load_folders = parse_load_folders(root)
    if not load_folders:
        return {"ok": False, "error": f"未找到 LoadFolders.xml: {root / 'LoadFolders.xml'}"}

    groups = _find_collision_groups(root, load_folders, language)

    members: Dict[str, Tuple[str, str]] = {}
    for g in groups:
        for f in g["files"]:
            members[f["file"].lower()] = (f["content_root"], f["file"])

    base_slugs: Dict[str, Set[str]] = defaultdict(set)
    for content_root, _ in members.values():
        base_slugs[_slug(content_root, keep_versions=False).lower()].add(content_root.lower())

    def slug_for(content_root: str) -> str:
        s = _slug(content_root, keep_versions=False)
        return s if len(base_slugs[s.lower()]) == 1 else _slug(content_root, keep_versions=True)

    cmap = load_collision_map(root)
    cmap.setdefault("version", 1)
    reverse = {
        (e["content_root"].lower(), e["renamed"].lower()): e["original"]
        for e in cmap["entries"]
    }

    renames: List[Dict[str, str]] = []
    skipped: List[Dict[str, str]] = []
    new_entries: List[Dict[str, str]] = []
    for content_root, file_rel in sorted(members.values()):
        src = root.joinpath(*file_rel.split("/"))
        ld = _lang_dir(root, content_root, language)
        rel_in_lang = src.relative_to(ld).as_posix()
        slug = slug_for(content_root)
        stem, ext = src.stem, src.suffix
        if stem.lower().endswith(f"__{slug.lower()}"):
            skipped.append({"file": file_rel, "reason": "already_renamed"})
            continue
        dst = src.with_name(f"{stem}__{slug}{ext}")
        if dst.exists():
            skipped.append({"file": file_rel, "reason": "target_exists", "target": _rel(dst, root)})
            continue
        renamed_rel = dst.relative_to(ld).as_posix()
        original = reverse.get((content_root.lower(), rel_in_lang.lower()), rel_in_lang)
        renames.append({"content_root": content_root, "from": file_rel, "to": _rel(dst, root)})
        new_entries.append({
            "content_root": content_root,
            "language": language,
            "original": original,
            "renamed": renamed_rel,
        })
        if apply:
            src.rename(dst)

    map_path: Optional[str] = None
    if apply and new_entries:
        replaced = {(e["content_root"].lower(), e["original"].lower()) for e in new_entries}
        kept = [
            e for e in cmap["entries"]
            if (e["content_root"].lower(), e["original"].lower()) not in replaced
        ]
        cmap["entries"] = kept + new_entries
        cmap["language"] = language
        map_path = str(save_collision_map(root, cmap))

    return {
        "ok": not any(s["reason"] == "target_exists" for s in skipped),
        "mode": "apply" if apply else "dry-run",
        "collision_group_count": len(groups),
        "rename_count": len(renames),
        "renames": renames,
        "skipped": skipped,
        "map_path": map_path or str(root / COLLISION_MAP_NAME),
    }
