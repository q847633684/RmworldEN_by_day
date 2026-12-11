"""
未翻译条目的扫描、分片与回写（供 cli.py scan-untranslated / apply-tsv 使用）

工作流：
1. scan_untranslated(root, out_dir)
   扫描汉化包 Languages/<中文>/{DefInjected,Keyed} 下仍为英文原文的单行元素，
   生成 all.json（权威索引）与 todo_NN.tsv（列：idx\\ttag\\ten）。
2. AI 把每个 todo_NN.tsv 译为 zh_NN.tsv（列：idx\\ttag\\tzh），idx 与 todo 一一对应。
3. apply_translations(work_dir, root, apply)
   读取所有 zh_*.tsv，按 all.json 定位行并回写（默认 dry-run）。
   写入前校验 XML 可解析；保留 UTF-8 BOM 与行尾（CRLF/LF）；原文件先备份。

限制：只处理单行元素（<tag>文本</tag> 同一行）；多行值与含子元素的值会被跳过。
"""

import datetime
import glob
import json
import os
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
ASCII_LETTER_RE = re.compile(r"[A-Za-z]")
ENTITY_RE = re.compile(r"&(lt|gt|amp|quot|apos);")
ELEMENT_LINE_RE = re.compile(r"^(\s*)<([A-Za-z0-9_.\-]+)>(.*?)</\2>(\s*)$")

ALL_JSON_NAME = "all.json"
TODO_GLOB = "todo_*.tsv"
ZH_GLOB = "zh_*.tsv"
DEFAULT_CHUNK_SIZE = 250
MAX_LISTED_MISMATCHES = 50


# ---------------------------------------------------------------------------
# 扫描
# ---------------------------------------------------------------------------


def _translation_xml_files(
    root: Path, language: str, subdirs: Tuple[str, ...], include_root: bool = False
) -> List[Path]:
    """
    列出 root 下 Languages/<language>/<subdir>/**/*.xml（可位于任意深度，如 1.7/模组/Mods/X/Languages/...）。
    默认跳过 root 顶层的 Languages/（汇总后的副本，与版本目录源文件重复）。
    """
    result: List[Path] = []
    for xml_file in sorted(root.rglob("*.xml")):
        parts = xml_file.relative_to(root).parts
        for i in range(len(parts) - 2):
            if i == 0 and parts[0] == "Languages" and not include_root:
                break
            if parts[i] == "Languages" and parts[i + 1] == language and parts[i + 2] in subdirs:
                result.append(xml_file)
                break
    return result


def _is_untranslated(value: str) -> bool:
    """仍是英文原文：不含中文，且含英文字母；跳过含子元素的值。"""
    if "<" in value:
        return False
    if CJK_RE.search(value):
        return False
    return bool(ASCII_LETTER_RE.search(value))


def _scan_file(xml_file: Path, rel: str) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """返回 (条目列表, 解析错误信息)。条目不含 idx，由调用方分配。"""
    text = xml_file.read_bytes().decode("utf-8-sig")
    try:
        ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as e:
        return [], str(e)

    items: List[Dict[str, Any]] = []
    for line_no, line in enumerate(text.split("\n"), 1):
        m = ELEMENT_LINE_RE.match(line.rstrip("\r"))
        if not m:
            continue
        tag, value = m.group(2), m.group(3)
        if _is_untranslated(value):
            items.append({"file": rel, "line": line_no, "tag": tag, "en": value})
    return items, None


def scan_untranslated(
    root_dir: str,
    out_dir: str,
    language: Optional[str] = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    force: bool = False,
    include_root: bool = False,
) -> Dict[str, Any]:
    """
    扫描未翻译条目并写出 all.json 与 todo_NN.tsv。

    Raises:
        FileExistsError: out_dir 已有 all.json 且未指定 force（防止覆盖旧的翻译工作区）
    """
    from user_config import UserConfigManager

    config = UserConfigManager.get_instance()
    lang = language or config.language_config.get_default_cn_language()
    subdirs = (
        config.language_config.get_value("definjected_dir", "DefInjected"),
        config.language_config.get_value("keyed_dir", "Keyed"),
    )

    root = Path(root_dir)
    work = Path(out_dir)
    all_json = work / ALL_JSON_NAME
    if all_json.exists() and not force:
        raise FileExistsError(f"{all_json} 已存在；请换一个 --out-dir，或加 --force 覆盖")
    work.mkdir(parents=True, exist_ok=True)
    if force:
        for old in work.glob(TODO_GLOB):
            old.unlink()

    items: List[Dict[str, Any]] = []
    parse_errors: List[Dict[str, str]] = []
    files = _translation_xml_files(root, lang, subdirs, include_root=include_root)
    for xml_file in files:
        rel = str(xml_file.relative_to(root)).replace("\\", "/")
        file_items, err = _scan_file(xml_file, rel)
        if err:
            parse_errors.append({"file": rel, "error": err})
        items.extend(file_items)

    for idx, it in enumerate(items):
        it["idx"] = idx

    all_json.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    chunk_size = max(1, int(chunk_size))
    todo_files: List[str] = []
    for chunk_no, start in enumerate(range(0, len(items), chunk_size)):
        todo = work / f"todo_{chunk_no:02d}.tsv"
        lines = [f"{it['idx']}\t{it['tag']}\t{it['en']}" for it in items[start:start + chunk_size]]
        todo.write_text("\n".join(lines) + "\n", encoding="utf-8")
        todo_files.append(str(todo))

    return {
        "work_dir": str(work),
        "language": lang,
        "xml_files_scanned": len(files),
        "untranslated_total": len(items),
        "chunk_size": chunk_size,
        "todo_files": todo_files,
        "parse_errors": parse_errors,
    }


# ---------------------------------------------------------------------------
# 回写
# ---------------------------------------------------------------------------


def _to_raw(text: str) -> str:
    """译文若已含 XML 实体（如 -&gt;）则保持；否则转义 & < >。"""
    if ENTITY_RE.search(text):
        return text
    return escape(text)


def _load_translations(work: Path, tag_by_idx: Dict[int, str]) -> Dict[int, str]:
    """
    读取 zh_*.tsv。支持两种格式：
    - 三列：idx\\ttag\\tzh（与 todo 一致，tag 列与 all.json 相符）
    - 两列：idx\\tzh（旧工作区格式）
    译文允许含制表符。
    """
    zh: Dict[int, str] = {}
    for p in sorted(glob.glob(str(work / ZH_GLOB))):
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.rstrip("\r\n")
                if not line.strip():
                    continue
                head, sep, rest = line.partition("\t")
                if not sep:
                    continue
                try:
                    idx = int(head)
                except ValueError:
                    continue
                tag, sep2, text = rest.partition("\t")
                if sep2 and tag == tag_by_idx.get(idx):
                    zh[idx] = text  # 三列
                else:
                    zh[idx] = rest  # 两列
    return zh


def apply_translations(
    work_dir: str,
    root_dir: str,
    apply: bool = False,
) -> Dict[str, Any]:
    """
    按 all.json 与 zh_*.tsv 回写译文。apply=False 时只做校验，不写任何文件。

    写入前：
    - 校验整文件 XML 可解析，失败则该文件整体不写；
    - 原文件备份到 work_dir/backup/<时间戳>/<相对路径>。
    """
    work = Path(work_dir)
    root = Path(root_dir)
    items: List[Dict[str, Any]] = json.loads((work / ALL_JSON_NAME).read_text(encoding="utf-8"))
    zh = _load_translations(work, {it["idx"]: it["tag"] for it in items})

    by_file: Dict[str, List[Dict[str, Any]]] = {}
    for it in items:
        by_file.setdefault(it["file"], []).append(it)

    known_idx = {it["idx"] for it in items}
    stats = {
        "changed": 0,
        "identity": 0,
        "already_applied": 0,
        "kept_existing": 0,
        "no_translation": 0,
        "mismatch": 0,
        "files_changed": 0,
    }
    unknown_idx = sorted(i for i in zh if i not in known_idx)
    mismatches: List[Dict[str, Any]] = []
    parse_failures: List[Dict[str, str]] = []
    backup_root = work / "backup" / datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    backed_up_dir: Optional[str] = None

    for rel, its in by_file.items():
        path = root.joinpath(*rel.split("/"))
        if not path.is_file():
            stats["mismatch"] += len(its)
            mismatches.append({"reason": "NO_FILE", "file": rel})
            continue

        raw = path.read_bytes()
        bom = raw.startswith(b"\xef\xbb\xbf")
        text = raw.decode("utf-8-sig")
        lines = text.split("\n")
        changed_here = 0

        for it in its:
            if it["idx"] not in zh or not zh[it["idx"]].strip():
                stats["no_translation"] += 1
                continue
            tr = _to_raw(zh[it["idx"]])
            if tr == it["en"]:
                stats["identity"] += 1
                continue

            ln = it["line"] - 1
            if ln < 0 or ln >= len(lines):
                stats["mismatch"] += 1
                mismatches.append({"reason": "LINE_RANGE", "file": rel, "line": it["line"], "tag": it["tag"]})
                continue

            body = lines[ln].rstrip("\r")
            cr = "\r" if lines[ln].endswith("\r") else ""
            m = re.match(r"^(\s*<%s>)(.*?)(</%s>)(\s*)$" % (re.escape(it["tag"]), re.escape(it["tag"])), body)
            if not m:
                stats["mismatch"] += 1
                mismatches.append({"reason": "NO_MATCH", "file": rel, "line": it["line"], "tag": it["tag"]})
                continue
            if m.group(2) == tr:
                stats["already_applied"] += 1  # 幂等：重复运行不报错
                continue
            if m.group(2) != it["en"]:
                if CJK_RE.search(m.group(2)):
                    # 已有另一版中文（如人工修改过），不覆盖
                    stats["kept_existing"] += 1
                    continue
                stats["mismatch"] += 1
                mismatches.append({
                    "reason": "VALUE_DIFF",
                    "file": rel,
                    "line": it["line"],
                    "tag": it["tag"],
                    "current": m.group(2)[:80],
                    "expected_en": it["en"][:80],
                })
                continue

            lines[ln] = m.group(1) + tr + m.group(3) + m.group(4) + cr
            changed_here += 1

        if not changed_here:
            continue

        out = "\n".join(lines)
        try:
            ET.fromstring(out.encode("utf-8"))
        except ET.ParseError as e:
            parse_failures.append({"file": rel, "error": str(e)})
            stats["mismatch"] += changed_here
            continue

        stats["changed"] += changed_here
        stats["files_changed"] += 1
        if apply:
            if backed_up_dir is None:
                backed_up_dir = str(backup_root)
            backup_path = backup_root.joinpath(*rel.split("/"))
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, backup_path)
            data = out.encode("utf-8")
            if bom:
                data = b"\xef\xbb\xbf" + data
            path.write_bytes(data)

    ok = not parse_failures and stats["mismatch"] == 0
    return {
        "ok": ok,
        "mode": "apply" if apply else "dry-run",
        "stats": stats,
        "unknown_idx": unknown_idx[:MAX_LISTED_MISMATCHES],
        "unknown_idx_count": len(unknown_idx),
        "parse_failures": parse_failures,
        "mismatch_count": stats["mismatch"],
        "mismatches": mismatches[:MAX_LISTED_MISMATCHES],
        "backup_dir": backed_up_dir if apply else None,
    }
