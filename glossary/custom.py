"""
自定义术语表（最高优先级）与统一查询。

- 自定义表：user_config/config/custom_glossary.yaml
  结构：custom_terms.entries = [{english, chinese, context, priority, note}]
  同一英文（忽略大小写）只保留一条；set 为 upsert，直接修正即可。
- 基础词典（只读查询）：official_game_terms / general_dictionary / adult_dictionary / artist_dictionary
  结构：每个顶层分类含 entries = [{english, chinese, ...}]
"""

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "user_config" / "config"
CUSTOM_PATH = CONFIG_DIR / "custom_glossary.yaml"
BASE_PATHS = [
    CONFIG_DIR / "official_game_terms.yaml",
    CONFIG_DIR / "general_dictionary.yaml",
    CONFIG_DIR / "adult_dictionary.yaml",
    CONFIG_DIR / "artist_dictionary.yaml",
]
CUSTOM_CATEGORY = "custom_terms"
DEFAULT_LIMIT = 50


# ---------------------------------------------------------------------------
# 读写自定义表
# ---------------------------------------------------------------------------


def _empty_doc() -> Dict[str, Any]:
    return {
        CUSTOM_CATEGORY: {
            "description": "用户与 AI 确认过的术语，优先级最高，覆盖基础词典",
            "entries": [],
        }
    }


def load_custom(path: Path = CUSTOM_PATH) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    with open(path, encoding="utf-8") as f:
        doc = yaml.load(f, Loader=_Loader) or {}
    entries = (doc.get(CUSTOM_CATEGORY) or {}).get("entries") or []
    return [dict(e) for e in entries if isinstance(e, dict) and e.get("english")]


def save_custom(entries: List[Dict[str, Any]], path: Path = CUSTOM_PATH) -> None:
    doc = _empty_doc()
    doc[CUSTOM_CATEGORY]["entries"] = entries
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        yaml.safe_dump(doc, f, allow_unicode=True, sort_keys=False, default_flow_style=False, width=1000)
    os.replace(tmp, path)


def _norm(en: str) -> str:
    return (en or "").strip().lower()


def upsert(
    english: str,
    chinese: str,
    context: str = "",
    note: str = "",
    priority: str = "high",
    path: Path = CUSTOM_PATH,
) -> Dict[str, Any]:
    """新增或修正一条自定义术语（按英文忽略大小写匹配）。返回 {action, entry}。"""
    english = (english or "").strip()
    chinese = (chinese or "").strip()
    if not english or not chinese:
        raise ValueError("english 与 chinese 都不能为空")

    entries = load_custom(path)
    entry = {
        "english": english,
        "chinese": chinese,
        "context": context or "",
        "priority": priority or "high",
        "note": note or "",
    }
    for i, e in enumerate(entries):
        if _norm(e.get("english")) == _norm(english):
            entries[i] = entry
            save_custom(entries, path)
            return {"action": "updated", "entry": entry}
    entries.append(entry)
    save_custom(entries, path)
    return {"action": "added", "entry": entry}


def delete(english: str, path: Path = CUSTOM_PATH) -> bool:
    entries = load_custom(path)
    kept = [e for e in entries if _norm(e.get("english")) != _norm(english)]
    if len(kept) == len(entries):
        return False
    save_custom(kept, path)
    return True


def import_tsv(tsv_path: Path, path: Path = CUSTOM_PATH) -> Dict[str, int]:
    """
    批量导入。TSV 列：english<TAB>chinese[<TAB>context[<TAB>note]]；
    以 # 开头的行与空行忽略；首行若第一列为 english 视为表头。
    """
    added = updated = skipped = 0
    with open(tsv_path, encoding="utf-8-sig") as f:
        rows = f.read().splitlines()
    for i, line in enumerate(rows):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split("\t")
        if i == 0 and parts[0].strip().lower() == "english":
            continue
        if len(parts) < 2 or not parts[0].strip() or not parts[1].strip():
            skipped += 1
            continue
        context = parts[2].strip() if len(parts) > 2 else ""
        note = parts[3].strip() if len(parts) > 3 else ""
        result = upsert(parts[0], parts[1], context=context, note=note, path=path)
        if result["action"] == "added":
            added += 1
        else:
            updated += 1
    return {"added": added, "updated": updated, "skipped": skipped}


# ---------------------------------------------------------------------------
# 查询
# ---------------------------------------------------------------------------


def _iter_base_entries(base_paths: List[Path]):
    for p in base_paths:
        if not p.is_file():
            continue
        with open(p, encoding="utf-8") as f:
            doc = yaml.load(f, Loader=_Loader) or {}
        for category, body in doc.items():
            if not isinstance(body, dict):
                continue
            for e in body.get("entries") or []:
                if isinstance(e, dict) and e.get("english") and e.get("chinese"):
                    yield p.stem, category, e


def _match(en: str, zh: str, query: str, exact: bool) -> bool:
    q = query.strip()
    if exact:
        return _norm(en) == q.lower()
    return q.lower() in (en or "").lower() or q in (zh or "")


def search(
    query: str,
    exact: bool = False,
    limit: int = DEFAULT_LIMIT,
    include_base: bool = True,
    custom_path: Path = CUSTOM_PATH,
    base_paths: Optional[List[Path]] = None,
) -> List[Dict[str, Any]]:
    """
    查询术语。自定义表结果排在最前（source=custom），再是基础词典（source=文件名）。
    exact=True 时只匹配英文（忽略大小写）；否则英文子串或中文子串匹配。
    """
    results: List[Dict[str, Any]] = []
    for e in load_custom(custom_path):
        if _match(e.get("english", ""), e.get("chinese", ""), query, exact):
            results.append({
                "source": "custom",
                "english": e.get("english", ""),
                "chinese": e.get("chinese", ""),
                "context": e.get("context", ""),
                "note": e.get("note", ""),
            })

    if include_base and len(results) < limit:
        for source, category, e in _iter_base_entries(base_paths or BASE_PATHS):
            if _match(str(e.get("english", "")), str(e.get("chinese", "")), query, exact):
                results.append({
                    "source": f"{source}/{category}",
                    "english": str(e.get("english", "")),
                    "chinese": str(e.get("chinese", "")),
                    "context": str(e.get("context", "")),
                    "note": "",
                })
                if len(results) >= limit:
                    break
    return results[:limit]


def base_translations_for(english: str, base_paths: Optional[List[Path]] = None) -> List[Dict[str, str]]:
    """返回基础词典中同一英文（忽略大小写）的既有译法，用于提示“覆盖了什么”。"""
    out = []
    for source, category, e in _iter_base_entries(base_paths or BASE_PATHS):
        if _norm(str(e.get("english", ""))) == _norm(english):
            out.append({"source": f"{source}/{category}", "chinese": str(e.get("chinese", ""))})
    return out
