"""sync_to_zh_pack 同名路径按 key 合并"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from extract.sync_to_zh_pack import merge_file


def _write_lang(path: Path, pairs):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ['<?xml version="1.0" encoding="utf-8"?>', "<LanguageData>"]
    for key, en, zh in pairs:
        lines.append(f"  <!--EN: {en}-->")
        lines.append(f"  <{key}>{zh}</{key}>")
    lines.append("</LanguageData>")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_merge_file_union_keeps_both_sides(tmp_path: Path):
    dst = tmp_path / "Languages" / "ChineseSimplified" / "Keyed" / "Keys.xml"
    src = tmp_path / "src" / "Keys.xml"
    _write_lang(dst, [("OldKey", "Old", "旧键")])
    _write_lang(src, [("NewKey", "New", "New")])
    kept, filled, total, new_entries = merge_file(src, dst)
    text = dst.read_text(encoding="utf-8")
    assert "OldKey" in text and "旧键" in text
    assert "NewKey" in text
    assert total >= 2
    assert any(e["key"] == "NewKey" for e in new_entries)


def test_merge_file_prefers_existing_chinese(tmp_path: Path):
    dst = tmp_path / "Languages" / "ChineseSimplified" / "Keyed" / "Keys.xml"
    src = tmp_path / "src" / "Keys.xml"
    _write_lang(dst, [("Shared", "Hello", "你好")])
    _write_lang(src, [("Shared", "Hello", "Hello")])
    merge_file(src, dst)
    text = dst.read_text(encoding="utf-8")
    assert "你好" in text
