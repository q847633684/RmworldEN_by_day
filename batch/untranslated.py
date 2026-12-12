"""
未翻译条目的扫描、分片、红线校验与回写（供 cli.py scan-untranslated / apply-tsv 使用）

工作流：
1. scan_untranslated(root, out_dir)
   扫描汉化包 Languages/<中文>/{DefInjected,Keyed} 下仍为英文原文的单行元素，
   生成 all.json（权威索引）、todo_NN.tsv（列：idx\\ttag\\ten）以及 hints_NN.json（该分片命中的术语约束）。
2. AI 把每个 todo_NN.tsv 译为 zh_NN.tsv（列：idx\\ttag\\tzh），idx 与 tag 均不可改动。
3. apply_translations(work_dir, root, apply, strict)
   读取所有 zh_*.tsv，执行红线 lint + 行匹配 + XML 校验（默认 dry-run）。
   写入前保留 UTF-8 BOM 与行尾（CRLF/LF），原文件先备份。

限制：只处理单行元素（<tag>文本</tag> 同一行）；多行值与含子元素的值会被跳过。
"""

import datetime
import glob
import json
import re
import shutil
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import unescape

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
ASCII_LETTER_RE = re.compile(r"[A-Za-z]")
# 仅匹配非合法 XML 实体的裸 &
BARE_AMP_RE = re.compile(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)")
ELEMENT_LINE_RE = re.compile(r"^(\s*)<([A-Za-z0-9_.\-]+)>(.*?)</\2>(\s*)$")

# 翻译红线检查正则
CURLY_PH_RE = re.compile(r"\{([^{}]+)\}")
SQUARE_PH_RE = re.compile(r"\[([^\[\]]+)\]")
COLOR_OPEN_RE = re.compile(r"(?:<|&lt;)color=[^>&]+(?:>|&gt;)")
COLOR_CLOSE_RE = re.compile(r"(?:<|&lt;)/color(?:>|&gt;)")
RULEPACK_SPLIT_RE = re.compile(r"^([^<>]+?)(?:->|-&gt;)")
FORBIDDEN_JUNK_WORDS = ("文本.todo", "已废弃")

ALL_JSON_NAME = "all.json"
TODO_GLOB = "todo_*.tsv"
HINTS_GLOB = "hints_*.json"
ZH_GLOB = "zh_*.tsv"
DEFAULT_CHUNK_SIZE = 250
IGNORED_DIRS = {".git", ".git-rewrite", ".vs", ".vscode", "__pycache__"}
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
        if any(p in IGNORED_DIRS for p in parts):
            continue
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
    with_hints: bool = True,
) -> Dict[str, Any]:
    """
    扫描未翻译条目并写出 all.json、todo_NN.tsv 与可选的 hints_NN.json（术语预注入）。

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
        for pat in (TODO_GLOB, HINTS_GLOB):
            for old in work.glob(pat):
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
    hint_files: List[str] = []
    extract_hints = None
    if with_hints:
        from glossary.custom import extract_hints_for_texts as extract_hints

    for chunk_no, start in enumerate(range(0, len(items), chunk_size)):
        chunk = items[start:start + chunk_size]
        todo = work / f"todo_{chunk_no:02d}.tsv"
        lines = [f"{it['idx']}\t{it['tag']}\t{it['en']}" for it in chunk]
        todo.write_text("\n".join(lines) + "\n", encoding="utf-8")
        todo_files.append(str(todo))

        if extract_hints is not None:
            hints = extract_hints([unescape(it["en"]) for it in chunk])
            hint_path = work / f"hints_{chunk_no:02d}.json"
            hint_path.write_text(json.dumps(hints, ensure_ascii=False, indent=2), encoding="utf-8")
            hint_files.append(str(hint_path))

    return {
        "work_dir": str(work),
        "language": lang,
        "xml_files_scanned": len(files),
        "untranslated_total": len(items),
        "chunk_size": chunk_size,
        "todo_files": todo_files,
        "hint_files": hint_files,
        "parse_errors": parse_errors,
    }


# ---------------------------------------------------------------------------
# 转义、加载与翻译红线检查
# ---------------------------------------------------------------------------


def _to_raw(text: str) -> str:
    """
    安全转义为 XML 文本节点内容：
    - 保留已存在的合法 XML 实体（&amp; &lt; &gt; &quot; &apos; &#...;），仅转义裸 &；
    - 转义所有未转义的 < 与 >，防止同一条内混有 -&gt; 与裸 & / < 时破坏 XML。
    """
    escaped = BARE_AMP_RE.sub("&amp;", text)
    return escaped.replace("<", "&lt;").replace(">", "&gt;")


def _load_translations(
    work: Path, tag_by_idx: Dict[int, str]
) -> Tuple[Dict[int, str], List[Dict[str, Any]]]:
    """
    读取 zh_*.tsv。支持两种格式：
    - 三列：idx\\ttag\\tzh（tag 必须与 all.json 一致；若含 3 列但 tag 不匹配，计入 tag_mismatches 阻断写入）
    - 两列：idx\\tzh（旧工作区格式）
    """
    zh: Dict[int, str] = {}
    tag_mismatches: List[Dict[str, Any]] = []
    for p in sorted(glob.glob(str(work / ZH_GLOB))):
        fname = Path(p).name
        with open(p, encoding="utf-8") as f:
            for line_no, line in enumerate(f, 1):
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
                if sep2:
                    expected = tag_by_idx.get(idx)
                    if expected is not None and tag != expected:
                        tag_mismatches.append({
                            "reason": "TSV_TAG_MISMATCH",
                            "tsv": fname,
                            "tsv_line": line_no,
                            "idx": idx,
                            "got_tag": tag,
                            "expected_tag": expected,
                        })
                        continue
                    zh[idx] = text
                else:
                    zh[idx] = rest
    return zh, tag_mismatches


def _normalize_curly_placeholder(inner: str) -> str:
    """对 {PAWN_gender ? he : she} 这类三元表达式只比较左侧变量名；其余原样保留。"""
    if "?" in inner or "？" in inner:
        return re.split(r"[?？]", inner, maxsplit=1)[0].strip() + "?"
    return inner.strip()


def lint_translation(en_raw: str, zh_raw: str) -> List[str]:
    """
    检查单条译文是否违反 RimWorld 翻译格式红线。返回违例说明列表（空即通过）。
    """
    errors: List[str] = []
    en_plain = unescape(en_raw)
    zh_plain = unescape(zh_raw)

    # 1. 花括号占位符集合一致（不增删、不与 [] 互换）
    en_curly = Counter(_normalize_curly_placeholder(m) for m in CURLY_PH_RE.findall(en_plain))
    zh_curly = Counter(_normalize_curly_placeholder(m) for m in CURLY_PH_RE.findall(zh_plain))
    if en_curly != zh_curly:
        errors.append(f"花括号占位符不匹配: 原文={dict(en_curly)} 译文={dict(zh_curly)}")

    # 2. 方括号占位符集合一致
    en_sq = Counter(m.strip() for m in SQUARE_PH_RE.findall(en_plain))
    zh_sq = Counter(m.strip() for m in SQUARE_PH_RE.findall(zh_plain))
    if en_sq != zh_sq:
        errors.append(f"方括号占位符不匹配: 原文={dict(en_sq)} 译文={dict(zh_sq)}")

    # 3. 花括号内部禁止全角 ？ / ：
    for inner in CURLY_PH_RE.findall(zh_plain):
        if "？" in inner or "：" in inner:
            errors.append(f"花括号内含全角符号: {{{inner}}}")

    # 4. <color=...> 与 </color> 成对闭合
    open_c = len(COLOR_OPEN_RE.findall(zh_raw))
    close_c = len(COLOR_CLOSE_RE.findall(zh_raw))
    if open_c != close_c:
        errors.append(f"<color> 标签未成对闭合: 开={open_c} 闭={close_c}")

    # 5. 换行符不得误写为 /n
    if "/n" in zh_plain and "/n" not in en_plain:
        errors.append("换行符误写为 /n（应为 \\n）")

    # 6. RulePack 规则左侧键名与括号条件禁止翻译
    m_en = RULEPACK_SPLIT_RE.match(en_plain)
    if m_en:
        m_zh = RULEPACK_SPLIT_RE.match(zh_plain)
        if not m_zh or m_zh.group(1).strip() != m_en.group(1).strip():
            errors.append(
                f"RulePack 左侧键名被改动: 原文='{m_en.group(1).strip()}' "
                f"译文='{m_zh.group(1).strip() if m_zh else ''}'"
            )

    # 7. 禁用占位废话
    for word in FORBIDDEN_JUNK_WORDS:
        if word in zh_plain:
            errors.append(f"包含禁用占位词: {word}")

    return errors


# ---------------------------------------------------------------------------
# 回写
# ---------------------------------------------------------------------------


def apply_translations(
    work_dir: str,
    root_dir: str,
    apply: bool = False,
    strict: bool = False,
) -> Dict[str, Any]:
    """
    按 all.json 与 zh_*.tsv 回写译文。apply=False 时只做校验，不写任何文件。
    strict=True 时若存在任何红线 lint 错误则 ok=False 且阻断 --apply 写入。

    写入前：
    - 校验整文件 XML 可解析，失败则该文件整体不写；
    - 原文件备份到 work_dir/backup/<时间戳>/<相对路径>。
    """
    work = Path(work_dir)
    root = Path(root_dir)
    items: List[Dict[str, Any]] = json.loads((work / ALL_JSON_NAME).read_text(encoding="utf-8"))
    tag_by_idx = {it["idx"]: it["tag"] for it in items}
    zh, tag_mismatches = _load_translations(work, tag_by_idx)

    by_file: Dict[str, List[Dict[str, Any]]] = {}
    for it in items:
        by_file.setdefault(it["file"], []).append(it)

    known_idx = set(tag_by_idx)
    stats = {
        "changed": 0,
        "identity": 0,
        "already_applied": 0,
        "kept_existing": 0,
        "no_translation": 0,
        "mismatch": len(tag_mismatches),
        "files_changed": 0,
    }
    unknown_idx = sorted(i for i in zh if i not in known_idx)
    mismatches: List[Dict[str, Any]] = list(tag_mismatches)
    lint_errors: List[Dict[str, Any]] = []
    parse_failures: List[Dict[str, str]] = []
    pending_writes: List[Tuple[Path, str, bytes, bool]] = []
    planned_changes: List[Dict[str, Any]] = []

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
        file_changes: List[Dict[str, Any]] = []

        for it in its:
            if it["idx"] not in zh or not zh[it["idx"]].strip():
                stats["no_translation"] += 1
                continue
            tr = _to_raw(zh[it["idx"]])
            if tr == it["en"]:
                stats["identity"] += 1
                continue

            item_lint = lint_translation(it["en"], tr)
            if item_lint:
                lint_errors.append({
                    "idx": it["idx"],
                    "file": rel,
                    "line": it["line"],
                    "tag": it["tag"],
                    "errors": item_lint,
                })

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
                stats["already_applied"] += 1
                continue
            if m.group(2) != it["en"]:
                if CJK_RE.search(m.group(2)):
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
            file_changes.append({
                "file": rel,
                "line": it["line"],
                "tag": it["tag"],
                "en": it["en"],
                "zh": zh[it["idx"]],
            })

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
        planned_changes.extend(file_changes)
        pending_writes.append((path, rel, out.encode("utf-8"), bom))

    blocked_reason: Optional[str] = None
    if strict and lint_errors:
        blocked_reason = f"strict 模式：存在 {len(lint_errors)} 条红线违例，已阻断写入"
    elif tag_mismatches:
        blocked_reason = f"存在 {len(tag_mismatches)} 条 TSV tag 不匹配，已阻断写入"
    elif parse_failures:
        blocked_reason = f"存在 {len(parse_failures)} 个文件 XML 校验失败（仅跳过这些文件）"

    backed_up_dir: Optional[str] = None
    written = 0
    if apply and pending_writes and not (strict and lint_errors) and not tag_mismatches:
        backup_root = work / "backup" / datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        backed_up_dir = str(backup_root)
        for path, rel, data, bom in pending_writes:
            backup_path = backup_root.joinpath(*rel.split("/"))
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, backup_path)
            path.write_bytes((b"\xef\xbb\xbf" + data) if bom else data)
            written += 1

    ok = not parse_failures and stats["mismatch"] == 0 and not (strict and lint_errors)
    return {
        "ok": ok,
        "mode": "apply" if apply else "dry-run",
        "strict": strict,
        "stats": stats,
        "written_files": written,
        "blocked_reason": blocked_reason,
        "unknown_idx": unknown_idx[:MAX_LISTED_MISMATCHES],
        "unknown_idx_count": len(unknown_idx),
        "parse_failures": parse_failures,
        "mismatch_count": stats["mismatch"],
        "mismatches": mismatches[:MAX_LISTED_MISMATCHES],
        "lint_error_count": len(lint_errors),
        "lint_errors": lint_errors[:MAX_LISTED_MISMATCHES],
        "backup_dir": backed_up_dir,
        "changes": planned_changes,
    }


def restore_backup(
    work_dir: str,
    root_dir: str,
    backup_dir: Optional[str] = None,
    apply: bool = False,
) -> Dict[str, Any]:
    """
    从备份目录还原 XML。backup_dir 缺省时取 work_dir/backup 下最新的一次备份。
    apply=False 只列出将还原的文件；apply=True 才覆盖回 root_dir。
    """
    work = Path(work_dir)
    root = Path(root_dir)
    if backup_dir is None:
        base = work / "backup"
        candidates = sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []
        if not candidates:
            return {"ok": False, "error": f"没有可用备份: {base}"}
        backup = candidates[-1]
    else:
        backup = Path(backup_dir)
        if not backup.is_dir():
            return {"ok": False, "error": f"备份目录不存在: {backup}"}

    planned: List[Dict[str, str]] = []
    for src in sorted(backup.rglob("*.xml")):
        rel = src.relative_to(backup)
        dst = root.joinpath(*rel.parts)
        planned.append({"file": str(rel).replace("\\", "/"), "target_exists": dst.is_file()})

    restored = 0
    if apply:
        for item in planned:
            src = backup.joinpath(*item["file"].split("/"))
            dst = root.joinpath(*item["file"].split("/"))
            ET.parse(src)  # 备份本身必须可解析
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            restored += 1

    return {
        "ok": True,
        "mode": "apply" if apply else "dry-run",
        "backup_dir": str(backup),
        "file_count": len(planned),
        "restored": restored,
        "files": planned[:MAX_LISTED_MISMATCHES],
    }


def render_markdown_report(result: Dict[str, Any], title: str = "翻译回写报告") -> str:
    """把 apply_translations 的结果渲染成 Markdown（供 apply-tsv --report 使用）。"""
    s = result["stats"]
    lines = [
        f"# {title}",
        "",
        f"- 模式：{result['mode']}（严格模式：{'是' if result.get('strict') else '否'}）",
        f"- 结果：{'通过' if result['ok'] else '未通过'}",
        f"- 阻断原因：{result.get('blocked_reason') or '无'}",
        f"- 写入文件数：{result.get('written_files', 0)}",
        f"- 备份目录：{result.get('backup_dir') or '无'}",
        "",
        "## 统计",
        "",
        "| 项 | 数量 |",
        "|---|---|",
    ]
    for key in ("changed", "identity", "already_applied", "kept_existing", "no_translation", "mismatch", "files_changed"):
        lines.append(f"| {key} | {s.get(key, 0)} |")

    if result.get("lint_errors"):
        lines += ["", "## 红线告警", "", "| idx | 文件 | 行 | tag | 问题 |", "|---|---|---|---|---|"]
        for e in result["lint_errors"]:
            lines.append(f"| {e['idx']} | {e['file']} | {e['line']} | {e['tag']} | {'；'.join(e['errors'])} |")

    if result.get("mismatches"):
        lines += ["", "## 不匹配", "", "| 原因 | 文件 | 行 | tag |", "|---|---|---|---|"]
        for m in result["mismatches"]:
            lines.append(f"| {m.get('reason')} | {m.get('file', '')} | {m.get('line', '')} | {m.get('tag', '')} |")

    changes = result.get("changes") or []
    lines += ["", f"## 改动明细（共 {len(changes)} 条）", ""]
    if changes:
        lines += ["| 文件 | 行 | tag | 原文 | 译文 |", "|---|---|---|---|---|"]
        for c in changes:
            en = c["en"].replace("|", "\\|")
            zh = c["zh"].replace("|", "\\|")
            lines.append(f"| {c['file']} | {c['line']} | {c['tag']} | {en} | {zh} |")
    else:
        lines.append("无改动。")
    lines.append("")
    return "\n".join(lines)
