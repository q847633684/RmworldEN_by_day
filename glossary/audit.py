"""
术语一致性检查（供 cli.py glossary audit 使用）

检查项：
1. custom_vs_base：自定义表与基础词典同一英文但译法不同（自定义表会覆盖，属于提示）
2. self_forbidden：自定义表自身矛盾——某条的中文译法里含了它 note 中“禁用”的词
3. work_dir（可选）：zh_*.tsv 译文是否用了自定义表的规定译名、是否出现禁用词
"""

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from glossary.custom import BASE_PATHS, CACHE_DB_PATH, CUSTOM_PATH, base_translations_for, load_custom

FORBIDDEN_RE = re.compile(r"禁用[：:]\s*([^；;。]+)")
MAX_LISTED = 100


def parse_forbidden_terms(note: str) -> List[str]:
    """从 note 中解析“禁用：A、B、C”形式的禁用词（忽略 /、括号后的说明）。"""
    out: List[str] = []
    for m in FORBIDDEN_RE.finditer(note or ""):
        for part in re.split(r"[、，,/]", m.group(1)):
            term = re.sub(r"[（(].*?[）)]", "", part).strip()
            term = term.strip("。 ")
            if 1 <= len(term) <= 12 and not term.startswith("仅"):
                out.append(term)
    return out


def _expected_options(chinese: str) -> List[str]:
    return [p.strip() for p in re.split(r"\s*/\s*", chinese or "") if p.strip()]


def audit_glossary(
    custom_path: Path = CUSTOM_PATH,
    base_paths: Optional[Sequence[Path]] = None,
    cache_db_path: Optional[Path] = None,
    work_dir: Optional[str] = None,
) -> Dict[str, Any]:
    entries = load_custom(custom_path)
    paths = list(base_paths) if base_paths is not None else BASE_PATHS
    db = cache_db_path or (CACHE_DB_PATH if base_paths is None else None)

    custom_vs_base: List[Dict[str, Any]] = []
    self_forbidden: List[Dict[str, Any]] = []
    for e in entries:
        en = e.get("english", "")
        zh = e.get("chinese", "")
        for hit in base_translations_for(en, base_paths=paths, cache_db_path=db):
            if hit["chinese"].strip() != zh.strip():
                custom_vs_base.append({
                    "english": en,
                    "custom_chinese": zh,
                    "base_source": hit["source"],
                    "base_chinese": hit["chinese"],
                })
        forbidden = parse_forbidden_terms(e.get("note", ""))
        for f in forbidden:
            if f and f in zh:
                self_forbidden.append({"english": en, "chinese": zh, "forbidden": f})

    result: Dict[str, Any] = {
        "ok": not self_forbidden,
        "custom_count": len(entries),
        "custom_vs_base_count": len(custom_vs_base),
        "self_forbidden_count": len(self_forbidden),
        "custom_vs_base": custom_vs_base[:MAX_LISTED],
        "self_forbidden": self_forbidden[:MAX_LISTED],
    }

    if work_dir:
        result.update(_audit_work_dir(Path(work_dir), entries))
        result["ok"] = result["ok"] and result["work_violation_count"] == 0
    return result


def _audit_work_dir(work: Path, entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    import json

    from batch.untranslated import _load_translations

    all_json = work / "all.json"
    if not all_json.is_file():
        return {"work_dir": str(work), "work_error": "缺少 all.json", "work_violation_count": 0, "work_violations": []}

    items = json.loads(all_json.read_text(encoding="utf-8"))
    tag_by_idx = {it["idx"]: it["tag"] for it in items}
    zh_map, _ = _load_translations(work, tag_by_idx)

    compiled = []
    for e in entries:
        en = (e.get("english") or "").strip()
        if not en:
            continue
        opts = _expected_options(e.get("chinese", ""))
        forb = parse_forbidden_terms(e.get("note", ""))
        pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(en) + r"(?![A-Za-z0-9])", re.IGNORECASE)
        compiled.append((en, opts, forb, pat))

    violations: List[Dict[str, Any]] = []
    checked = 0
    for it in items:
        idx = it["idx"]
        if idx not in zh_map:
            continue
        checked += 1
        zh = zh_map[idx]
        en_plain = it["en"]
        for en, opts, forb, pat in compiled:
            if not pat.search(en_plain):
                continue
            if opts and not any(o in zh for o in opts):
                violations.append({
                    "idx": idx, "file": it["file"], "line": it["line"],
                    "reason": "TERM_NOT_USED", "english": en,
                    "expected_any_of": opts, "translation": zh[:120],
                })
            for f in forb:
                if f and f in zh:
                    violations.append({
                        "idx": idx, "file": it["file"], "line": it["line"],
                        "reason": "FORBIDDEN_TERM_USED", "english": en,
                        "forbidden": f, "translation": zh[:120],
                    })

    return {
        "work_dir": str(work),
        "work_checked_items": checked,
        "work_violation_count": len(violations),
        "work_violations": violations[:MAX_LISTED],
    }
