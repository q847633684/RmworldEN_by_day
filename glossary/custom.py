"""
自定义术语表（最高优先级）与带 SQLite 缓存的统一查询。

- 自定义表：user_config/config/custom_glossary.yaml
  结构：custom_terms.entries = [{english, chinese, context, priority, note}]
  同一英文（忽略大小写）只保留一条；set 为 upsert，直接修正即可。
- 基础词典（只读查询）：official_game_terms / general_dictionary / adult_dictionary / artist_dictionary
  首次查询时按 mtime_ns + size 构建本地只读缓存 .cache/glossary.db，后续查询 < 20ms。
"""

import os
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import yaml

_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "user_config" / "config"
CACHE_DB_PATH = PROJECT_ROOT / ".cache" / "glossary.db"
CUSTOM_PATH = CONFIG_DIR / "custom_glossary.yaml"
BASE_PATHS = [
    CONFIG_DIR / "official_game_terms.yaml",
    CONFIG_DIR / "general_dictionary.yaml",
    CONFIG_DIR / "adult_dictionary.yaml",
    CONFIG_DIR / "artist_dictionary.yaml",
]
CUSTOM_CATEGORY = "custom_terms"
DEFAULT_LIMIT = 50
WORD_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9\-']{2,}")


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
    批量导入（一次读取、内存合并、末尾一次落盘）。
    TSV 列：english<TAB>chinese[<TAB>context[<TAB>note]]；
    以 # 开头的行与空行忽略；首行若第一列为 english 视为表头。
    """
    entries = load_custom(path)
    index_by_norm: Dict[str, int] = {_norm(e.get("english", "")): i for i, e in enumerate(entries)}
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
        en = parts[0].strip()
        zh = parts[1].strip()
        context = parts[2].strip() if len(parts) > 2 else ""
        note = parts[3].strip() if len(parts) > 3 else ""
        entry = {
            "english": en,
            "chinese": zh,
            "context": context,
            "priority": "high",
            "note": note,
        }
        key = _norm(en)
        if key in index_by_norm:
            entries[index_by_norm[key]] = entry
            updated += 1
        else:
            index_by_norm[key] = len(entries)
            entries.append(entry)
            added += 1

    if added or updated:
        save_custom(entries, path)
    return {"added": added, "updated": updated, "skipped": skipped}


# ---------------------------------------------------------------------------
# 基础词典 SQLite 缓存索引
# ---------------------------------------------------------------------------


def _iter_base_entries(base_paths: Sequence[Path]):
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


def _base_fingerprint(base_paths: Sequence[Path]) -> List[Tuple[str, int, int]]:
    fp: List[Tuple[str, int, int]] = []
    for p in base_paths:
        if p.is_file():
            st = p.stat()
            fp.append((str(p.resolve()), st.st_mtime_ns, st.st_size))
    return fp


def _ensure_cache_db(base_paths: Sequence[Path], db_path: Path = CACHE_DB_PATH) -> sqlite3.Connection:
    fp = _base_fingerprint(base_paths)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    if db_path.is_file():
        try:
            conn = sqlite3.connect(str(db_path))
            cur = conn.execute("SELECT path, mtime_ns, size FROM meta ORDER BY path")
            cached_fp = cur.fetchall()
            if cached_fp == sorted(fp):
                return conn
            conn.close()
        except sqlite3.Error:
            pass

    # 重建到临时库再原子替换，避免并发/中断留下半截库
    tmp_db = db_path.with_suffix(".db.tmp")
    if tmp_db.exists():
        tmp_db.unlink()
    conn = sqlite3.connect(str(tmp_db))
    try:
        conn.execute("PRAGMA synchronous = OFF")
        conn.execute("PRAGMA journal_mode = MEMORY")
        conn.execute("CREATE TABLE meta (path TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER)")
        conn.execute(
            "CREATE TABLE entries ("
            "source TEXT, english TEXT, english_lower TEXT, chinese TEXT, context TEXT"
            ")"
        )
        rows = []
        for stem, category, e in _iter_base_entries(base_paths):
            en = str(e.get("english", "")).strip()
            zh = str(e.get("chinese", "")).strip()
            ctx = str(e.get("context", "") or "")
            if en and zh:
                rows.append((f"{stem}/{category}", en, en.lower(), zh, ctx))
        conn.executemany("INSERT INTO entries VALUES (?, ?, ?, ?, ?)", rows)
        conn.executemany("INSERT INTO meta VALUES (?, ?, ?)", sorted(fp))
        conn.execute("CREATE INDEX idx_en_lower ON entries(english_lower)")
        conn.commit()
    finally:
        conn.close()

    os.replace(tmp_db, db_path)
    return sqlite3.connect(str(db_path))


def _query_base_via_db(
    conn: sqlite3.Connection,
    query: str,
    exact: bool,
    limit: int,
) -> List[Dict[str, Any]]:
    q = query.strip()
    ql = q.lower()
    if exact:
        cur = conn.execute(
            "SELECT source, english, chinese, context FROM entries WHERE english_lower = ? LIMIT ?",
            (ql, limit),
        )
    else:
        like_en = f"%{ql}%"
        like_zh = f"%{q}%"
        cur = conn.execute(
            "SELECT source, english, chinese, context FROM entries "
            "WHERE english_lower LIKE ? OR chinese LIKE ? LIMIT ?",
            (like_en, like_zh, limit),
        )
    return [
        {"source": s, "english": en, "chinese": zh, "context": ctx, "note": ""}
        for s, en, zh, ctx in cur.fetchall()
    ]


# ---------------------------------------------------------------------------
# 查询与分片预注入
# ---------------------------------------------------------------------------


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
    cache_db_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """
    查询术语。自定义表结果排在最前（source=custom），再是基础词典（经 SQLite 缓存加速）。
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
        remaining = limit - len(results)
        paths = base_paths if base_paths is not None else BASE_PATHS
        use_db = cache_db_path or (CACHE_DB_PATH if base_paths is None else None)
        if use_db is not None:
            conn = _ensure_cache_db(paths, use_db)
            try:
                results.extend(_query_base_via_db(conn, query, exact=exact, limit=remaining))
            finally:
                conn.close()
        else:
            for source, category, e in _iter_base_entries(paths):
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


def search_batch(
    queries: Sequence[str],
    exact: bool = False,
    limit_per_query: int = 10,
    include_base: bool = True,
    custom_path: Path = CUSTOM_PATH,
    base_paths: Optional[List[Path]] = None,
    cache_db_path: Optional[Path] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """一次进程内批量查询多个术语，只打开一次自定义表与缓存库。"""
    custom_entries = load_custom(custom_path)
    paths = base_paths if base_paths is not None else BASE_PATHS
    use_db = cache_db_path or (CACHE_DB_PATH if base_paths is None else None)
    conn: Optional[sqlite3.Connection] = None
    if include_base and use_db is not None:
        conn = _ensure_cache_db(paths, use_db)

    out: Dict[str, List[Dict[str, Any]]] = {}
    try:
        for raw_q in queries:
            q = raw_q.strip()
            if not q or q in out:
                continue
            hits: List[Dict[str, Any]] = []
            for e in custom_entries:
                if _match(e.get("english", ""), e.get("chinese", ""), q, exact):
                    hits.append({
                        "source": "custom",
                        "english": e.get("english", ""),
                        "chinese": e.get("chinese", ""),
                        "context": e.get("context", ""),
                        "note": e.get("note", ""),
                    })
            if include_base and len(hits) < limit_per_query:
                rem = limit_per_query - len(hits)
                if conn is not None:
                    hits.extend(_query_base_via_db(conn, q, exact=exact, limit=rem))
                else:
                    for source, category, e in _iter_base_entries(paths):
                        if _match(str(e.get("english", "")), str(e.get("chinese", "")), q, exact):
                            hits.append({
                                "source": f"{source}/{category}",
                                "english": str(e.get("english", "")),
                                "chinese": str(e.get("chinese", "")),
                                "context": str(e.get("context", "")),
                                "note": "",
                            })
                            if len(hits) >= limit_per_query:
                                break
            out[q] = hits[:limit_per_query]
    finally:
        if conn is not None:
            conn.close()
    return out


def extract_hints_for_texts(
    texts: Sequence[str],
    custom_path: Path = CUSTOM_PATH,
    base_paths: Optional[List[Path]] = None,
    cache_db_path: Optional[Path] = None,
    max_official_hints: int = 80,
) -> Dict[str, Any]:
    """
    从一批英文待翻译文本中自动提取命中的术语约束（自定义表全部命中 + 官方术语精确词命中）。
    供 scan-untranslated 生成 hints_NN.json 或 glossary search --from-tsv 使用。
    """
    joined_lower = "\n".join(texts).lower()
    custom_hits: List[Dict[str, Any]] = []
    custom_norms: Set[str] = set()

    for e in load_custom(custom_path):
        en = e.get("english", "").strip()
        if not en:
            continue
        en_l = en.lower()
        # 整词边界匹配，避免短词误伤（如 "ion" 命中 "action"）
        if re.search(r"(?<![A-Za-z0-9])" + re.escape(en_l) + r"(?![A-Za-z0-9])", joined_lower):
            custom_norms.add(en_l)
            custom_hits.append({
                "english": en,
                "chinese": e.get("chinese", ""),
                "context": e.get("context", ""),
                "note": e.get("note", ""),
            })

    # 抽取文本中的候选词，查 official_game_terms（仅精确匹配，避免噪音）
    tokens: Set[str] = set()
    for t in texts:
        for tok in WORD_TOKEN_RE.findall(t):
            tl = tok.lower()
            if tl not in custom_norms:
                tokens.add(tl)

    official_hits: List[Dict[str, str]] = []
    paths = base_paths if base_paths is not None else BASE_PATHS
    use_db = cache_db_path or (CACHE_DB_PATH if base_paths is None else None)
    if tokens and use_db is not None:
        conn = _ensure_cache_db(paths, use_db)
        try:
            tok_list = sorted(tokens)
            seen_en: Set[str] = set()
            # SQLite 单次 IN 参数上限 999，分批查
            for start in range(0, len(tok_list), 500):
                batch = tok_list[start:start + 500]
                placeholders = ",".join("?" for _ in batch)
                cur = conn.execute(
                    f"SELECT english, chinese FROM entries "
                    f"WHERE source LIKE 'official_game_terms/%' AND english_lower IN ({placeholders})",
                    batch,
                )
                for en, zh in cur.fetchall():
                    el = en.lower()
                    if el in seen_en:
                        continue
                    seen_en.add(el)
                    official_hits.append({"english": en, "chinese": zh})
                    if len(official_hits) >= max_official_hints:
                        break
                if len(official_hits) >= max_official_hints:
                    break
        finally:
            conn.close()

    return {
        "custom": custom_hits,
        "official": official_hits,
    }


def base_translations_for(
    english: str,
    base_paths: Optional[List[Path]] = None,
    cache_db_path: Optional[Path] = None,
) -> List[Dict[str, str]]:
    """返回基础词典中同一英文（忽略大小写）的既有译法，用于提示“覆盖了什么”。"""
    paths = base_paths if base_paths is not None else BASE_PATHS
    use_db = cache_db_path or (CACHE_DB_PATH if base_paths is None else None)
    if use_db is not None:
        conn = _ensure_cache_db(paths, use_db)
        try:
            cur = conn.execute(
                "SELECT source, chinese FROM entries WHERE english_lower = ?",
                (_norm(english),),
            )
            return [{"source": s, "chinese": zh} for s, zh in cur.fetchall()]
        finally:
            conn.close()

    out = []
    for source, category, e in _iter_base_entries(paths):
        if _norm(str(e.get("english", ""))) == _norm(english):
            out.append({"source": f"{source}/{category}", "chinese": str(e.get("chinese", ""))})
    return out
