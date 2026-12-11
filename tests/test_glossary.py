"""测试自定义术语表（glossary.custom）"""
import sys
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from glossary import custom  # noqa: E402


def _base_file(tmp_path: Path) -> Path:
    p = tmp_path / "base.yaml"
    p.write_text(
        yaml.safe_dump(
            {"cat": {"description": "d", "entries": [
                {"english": "Pawn", "chinese": "典当", "context": "x", "priority": "high"},
                {"english": "Colony", "chinese": "殖民地", "context": "x", "priority": "high"},
            ]}},
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    return p


def test_upsert_adds_then_updates_case_insensitively(tmp_path):
    path = tmp_path / "custom.yaml"

    first = custom.upsert("Pawn", "殖民者", path=path)
    second = custom.upsert("pawn", "殖民者（修正）", path=path)

    assert first["action"] == "added"
    assert second["action"] == "updated"
    entries = custom.load_custom(path)
    assert len(entries) == 1
    assert entries[0]["chinese"] == "殖民者（修正）"


def test_custom_overrides_base_and_comes_first(tmp_path):
    path = tmp_path / "custom.yaml"
    base = _base_file(tmp_path)
    custom.upsert("Pawn", "殖民者", path=path)

    results = custom.search("pawn", exact=True, custom_path=path, base_paths=[base])

    assert len(results) == 2  # 自定义 1 条 + 基础词典 1 条
    assert results[0]["source"] == "custom"
    assert results[0]["chinese"] == "殖民者"
    assert results[1]["chinese"] == "典当"


def test_base_translations_for_reports_override(tmp_path):
    base = _base_file(tmp_path)
    hits = custom.base_translations_for("Pawn", base_paths=[base])
    assert hits and hits[0]["chinese"] == "典当"


def test_delete(tmp_path):
    path = tmp_path / "custom.yaml"
    custom.upsert("Pawn", "殖民者", path=path)
    assert custom.delete("PAWN", path=path) is True
    assert custom.delete("PAWN", path=path) is False
    assert custom.load_custom(path) == []


def test_import_tsv_with_header_and_comments(tmp_path):
    path = tmp_path / "custom.yaml"
    tsv = tmp_path / "terms.tsv"
    tsv.write_text(
        "english\tchinese\tcontext\tnote\n"
        "# 注释行\n"
        "Gravship\t重力飞船\tship\t\n"
        "Colony\t殖民地\n"
        "\n"
        "Bad\t\n",
        encoding="utf-8",
    )

    stats = custom.import_tsv(tsv, path=path)

    assert stats == {"added": 2, "updated": 0, "skipped": 1}
    again = custom.import_tsv(tsv, path=path)
    assert again["updated"] == 2


def test_search_without_base_only_returns_custom(tmp_path):
    path = tmp_path / "custom.yaml"
    base = _base_file(tmp_path)
    custom.upsert("Colony", "殖民地", path=path)

    results = custom.search("colony", include_base=False, custom_path=path, base_paths=[base])

    assert len(results) == 1
    assert results[0]["source"] == "custom"


def test_sqlite_cache_and_batch_search_and_hints(tmp_path):
    custom_path = tmp_path / "custom.yaml"
    base = _base_file(tmp_path)
    cache_db = tmp_path / "glossary.db"
    custom.upsert("Pawn", "殖民者", path=custom_path)

    r1 = custom.search("pawn", exact=True, custom_path=custom_path, base_paths=[base], cache_db_path=cache_db)
    assert cache_db.is_file()
    assert len(r1) == 2
    assert r1[0]["chinese"] == "殖民者"

    batch = custom.search_batch(
        ["Pawn", "Colony"], exact=True, custom_path=custom_path, base_paths=[base], cache_db_path=cache_db
    )
    assert batch["Pawn"][0]["chinese"] == "殖民者"
    assert batch["Colony"][0]["chinese"] == "殖民地"

    hints = custom.extract_hints_for_texts(
        ["A Pawn visits the Colony"], custom_path=custom_path, base_paths=[base], cache_db_path=cache_db
    )
    assert any(h["english"] == "Pawn" for h in hints["custom"])
