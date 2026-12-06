"""
翻译文件路径规范化与同名碰撞处理。

避免 Keyed 只留 basename、或斜杠不一致时，不同来源写入同一相对路径互相覆盖。
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, TypeVar

T = TypeVar("T")


def normalize_slash(path: str) -> str:
    return (path or "").replace("\\", "/").strip().lstrip("/")


def normalize_keyed_rel(file_path: str) -> str:
    """
    得到相对 Keyed/ 的输出路径，保留子目录（不再只取 basename）。
    """
    p = normalize_slash(file_path)
    if not p:
        return "Keyed.xml"
    lower = p.lower()
    marker = "/keyed/"
    idx = lower.rfind(marker)
    if idx >= 0:
        p = p[idx + len(marker) :]
    elif lower.startswith("keyed/"):
        p = p[len("keyed/") :]
    p = normalize_slash(p)
    if not p:
        return "Keyed.xml"
    if not p.lower().endswith(".xml"):
        p = f"{p}.xml"
    return p


def normalize_definjected_rel(rel_path: str) -> str:
    """统一 DefInjected 相对路径（斜杠、去前缀）。"""
    p = normalize_slash(rel_path)
    if not p:
        return "UnknownDef/unknown.xml"
    lower = p.lower()
    marker = "/definjected/"
    idx = lower.rfind(marker)
    if idx >= 0:
        p = p[idx + len(marker) :]
    elif lower.startswith("definjected/"):
        p = p[len("definjected/") :]
    p = normalize_slash(p)
    if not p.lower().endswith(".xml"):
        p = f"{p}.xml"
    return p or "UnknownDef/unknown.xml"


def merge_groups_by_output_path(
    groups: Dict[str, List[T]],
    *,
    normalize_path,
    item_key,
    on_collision: Optional[Callable[[str, str, str], None]] = None,
    on_key_conflict: Optional[Callable[[str, object, T, T], None]] = None,
) -> Dict[str, List[T]]:
    """
    将「源路径 → 条目列表」按规范化后的输出路径重分组。
    同输出路径下按 item_key 去重：先到保留，冲突可回调。
    """
    out: Dict[str, Dict[object, T]] = {}
    source_for: Dict[str, List[str]] = {}
    for src_path, items in groups.items():
        out_rel = normalize_path(src_path)
        bucket = out.setdefault(out_rel, {})
        sources = source_for.setdefault(out_rel, [])
        if src_path not in sources:
            if sources and on_collision is not None:
                on_collision(out_rel, src_path, sources[0])
            sources.append(src_path)
        for item in items:
            k = item_key(item)
            if k in bucket:
                if on_key_conflict is not None:
                    on_key_conflict(out_rel, k, bucket[k], item)
                continue
            bucket[k] = item
    return {path: list(m.values()) for path, m in out.items()}


def find_duplicate_basenames(paths: Iterable[str]) -> Dict[str, List[str]]:
    """basename → 出现过的完整相对路径列表（仅返回发生碰撞的）。"""
    by_base: Dict[str, List[str]] = {}
    for p in paths:
        norm = normalize_slash(str(p))
        base = Path(norm).name.lower()
        by_base.setdefault(base, []).append(norm)
    return {b: ps for b, ps in by_base.items() if len(set(ps)) > 1}
