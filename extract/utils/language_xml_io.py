"""
LanguageData XML 读写：支持扁平 key 与 flat_with_li 列表（容器 + <li>）。

key 约定与 DefInjected 提取器一致：
  - 普通字段：DefName.field
  - 列表项：DefName.field.0 / DefName.field.1
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

EntryMap = Dict[str, Tuple[str, Optional[str]]]


def _local(tag: object) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return tag


def _xml_escape(text: str) -> str:
    return (
        (text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def sanitize_xml_name(name: str) -> str:
    """LanguageData 标签名仅允许 XML Name 安全字符（禁中文括号等）。"""
    clean = re.sub(r"[^A-Za-z0-9_.\-]", ".", name or "")
    if clean and not re.match(r"^[A-Za-z_]", clean):
        clean = "_" + clean
    return clean or "_empty"


def _xml_comment_body(text: str) -> str:
    """注释正文：先防 '--' 破注释，再做实体转义。"""
    from utils.utils import sanitize_xml_comment

    return _xml_escape(sanitize_xml_comment(text or ""))


def split_list_key(key: str) -> Optional[Tuple[str, int]]:
    """若 key 为 container.N（N 为数字）则返回 (container, N)，否则 None。"""
    if not key or "." not in key:
        return None
    head, _, tail = key.rpartition(".")
    if head and tail.isdigit():
        return head, int(tail)
    return None


def parse_language_xml_entries(path: Path) -> EntryMap:
    """
    解析 LanguageData：叶子字段与 <li> 列表项均进入扁平 key map。
    跳过根下裸 <li>（损坏残留），避免写成 key=li 覆盖。
    """
    out: EntryMap = {}
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")
        tree = ET.parse(path)
        root = tree.getroot()
    except (ET.ParseError, OSError):
        return out

    en_comments = [
        re.sub(r"\s+", " ", m.group(1)).strip()
        for m in re.finditer(r"<!--\s*EN:\s*(.*?)\s*-->", raw, flags=re.S)
    ]
    parent_map = {child: node for node in root.iter() for child in list(node)}
    en_idx = 0

    def _next_en() -> Optional[str]:
        nonlocal en_idx
        en = en_comments[en_idx] if en_idx < len(en_comments) else None
        en_idx += 1
        return en

    for node in root.iter():
        if node is root or not isinstance(node.tag, str):
            continue
        tag = _local(node.tag)
        if not tag:
            continue

        elem_children = [c for c in list(node) if isinstance(c.tag, str)]
        has_li = any(_local(c.tag) == "li" for c in elem_children)

        # 列表容器：条目由子 <li> 产生
        if has_li:
            continue
        # 其它非空容器（嵌套树中间层）跳过
        if elem_children and not (node.text or "").strip():
            continue

        if tag == "li":
            parent = parent_map.get(node)
            if parent is None or parent is root:
                # 根下裸 li：损坏残留，跳过且不消耗 EN（文件里注释仍在，下面顺序可能偏；
                # 但裸 li 通常已无正确 EN 配对，宁可少配对也不要写坏）
                continue
            parent_tag = _local(parent.tag)
            if not parent_tag:
                continue
            li_siblings = [
                c
                for c in list(parent)
                if isinstance(c.tag, str) and _local(c.tag) == "li"
            ]
            try:
                idx = li_siblings.index(node)
            except ValueError:
                idx = 0
            # flat_with_li：容器一般是 LanguageData 直接子节点，标签即完整路径
            # 若容器仍嵌套，拼上祖先（少见）
            parts: List[str] = []
            p = parent
            while p is not None and p is not root:
                pt = _local(p.tag)
                if pt and pt != "li":
                    parts.append(pt)
                p = parent_map.get(p)
            parts.reverse()
            key = ".".join(parts + [str(idx)]) if parts else str(idx)
            text = (node.text or "").strip()
            out[key] = (text, _next_en())
            continue

        if not elem_children:
            out[tag] = ((node.text or "").strip(), _next_en())

    return out


def write_language_data(dst: Path, merged: EntryMap) -> None:
    """按 flat_with_li 写回：普通 key 平铺，*.N 收成容器 + <li>。"""
    simple: List[Tuple[str, str, Optional[str]]] = []
    lists: Dict[str, List[Tuple[int, str, Optional[str]]]] = {}
    # 先规范化标签名，避免中文括号等写出非法 XML
    normalized: EntryMap = {}
    for key, (val, en) in merged.items():
        if key == "li" or not key:
            continue
        clean = sanitize_xml_name(key)
        if clean == "li":
            continue
        prev = normalized.get(clean)
        if prev is None:
            normalized[clean] = (val, en)
        else:
            # 保留更像已译的正文
            pv, pe = prev
            prefer_new = sum(1 for ch in (val or "") if "\u4e00" <= ch <= "\u9fff") > sum(
                1 for ch in (pv or "") if "\u4e00" <= ch <= "\u9fff"
            )
            normalized[clean] = (val, en) if prefer_new else (pv, pe or en)

    for key, (val, en) in normalized.items():
        split = split_list_key(key)
        if split:
            container, idx = split
            lists.setdefault(sanitize_xml_name(container), []).append(
                (idx, val or "", en)
            )
        else:
            simple.append((key, val or "", en))

    ordered: List[
        Tuple[str, str, Optional[str], Optional[List[Tuple[int, str, Optional[str]]]]]
    ] = []
    for k, t, en in simple:
        ordered.append((k, t, en, None))
    for container, items in lists.items():
        ordered.append((container, "", None, sorted(items, key=lambda x: x[0])))
    ordered.sort(key=lambda x: x[0])

    lines = ["<?xml version='1.0' encoding='UTF-8'?>", "<LanguageData>"]
    for sort_key, text, en, list_items in ordered:
        if list_items is not None:
            lines.append(f"  <{sort_key}>")
            for _, li_text, li_en in list_items:
                en_show = li_en or li_text
                lines.append(f"    <!--EN: {_xml_comment_body(en_show)}-->")
                lines.append(f"    <li>{_xml_escape(li_text)}</li>")
            lines.append(f"  </{sort_key}>")
        else:
            en_show = en or text
            lines.append(f"  <!--EN: {_xml_comment_body(en_show)}-->")
            lines.append(f"  <{sort_key}>{_xml_escape(text)}</{sort_key}>")
    lines.append("</LanguageData>")
    lines.append("")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text("\n".join(lines), encoding="utf-8")


def merge_entry_maps(
    src_map: EntryMap,
    dst_map: EntryMap,
    *,
    looks_translated,
) -> Tuple[EntryMap, int, int, List[str]]:
    """
    并集合并：已有中文优先。
    返回 (merged, kept, filled, new_keys)。
    """
    kept = 0
    filled = 0
    new_keys: List[str] = []
    merged: EntryMap = {}
    for key in set(src_map) | set(dst_map):
        src_val, src_en = src_map.get(key, ("", None))
        dst_val, dst_en = dst_map.get(key, ("", None))
        if key in dst_map and looks_translated(dst_val, dst_en or src_en):
            merged[key] = (dst_val, dst_en or src_en)
            kept += 1
        elif key in src_map:
            merged[key] = (src_val, src_en)
            filled += 1
            if key not in dst_map or not looks_translated(dst_val, dst_en or src_en):
                new_keys.append(key)
        else:
            merged[key] = (dst_val, dst_en)
            kept += 1
    return merged, kept, filled, new_keys


def _looks_translated_text(text: str, en: Optional[str]) -> bool:
    if not text or not str(text).strip():
        return False
    t = str(text).strip()
    if en and t == str(en).strip():
        return False
    return sum(1 for ch in t if "\u4e00" <= ch <= "\u9fff") > 0


def apply_updates_to_entries(
    base: EntryMap,
    updates: List[Tuple],
) -> EntryMap:
    """
    将合并写回条目应用到 base。
    updates 项：(key, text, tag, rel_path, en_text, history) 或至少含 key/text/en/history。
    已有中文时，不会被未翻译英文正文覆盖（只刷新 EN）。
    """
    out = dict(base)
    for item in updates:
        key = item[0]
        text = item[1] if len(item) > 1 else ""
        en = item[4] if len(item) > 4 else text
        history = (item[5] if len(item) > 5 else "") or ""
        clean = re.sub(r"[^A-Za-z0-9_.\-]", ".", key or "")
        if clean and not re.match(r"^[A-Za-z_]", clean):
            clean = "_" + clean
        if not clean or clean == "li":
            continue
        if (
            ("重复key，需删除" in history)
            or ("过时key，需删除" in history)
            or ("未识别字段，谨慎删除" in history)
        ):
            out.pop(clean, None)
            continue
        new_text = text or ""
        new_en = en
        old = out.get(clean)
        if old:
            old_text, old_en = old
            incoming_untranslated = (not _looks_translated_text(new_text, new_en)) or (
                new_en and str(new_text).strip() == str(new_en).strip()
            )
            if _looks_translated_text(old_text, old_en or new_en) and incoming_untranslated:
                out[clean] = (old_text, new_en or old_en)
                continue
        out[clean] = (new_text, new_en)
    return out
