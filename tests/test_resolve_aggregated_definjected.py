"""旧 DefType.xml 与新 basename 并存时迁中文并删聚合文件"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from extract.sync_to_zh_pack import resolve_aggregated_definjected_dir


def _write(path: Path, pairs, decl: str = "<?xml version='1.0' encoding='UTF-8'?>"):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [decl, "<LanguageData>"]
    for key, en, zh in pairs:
        lines.append(f"  <!--EN: {en}-->")
        lines.append(f"  <{key}>{zh}</{key}>")
    lines.append("</LanguageData>")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_migrate_chinese_from_agg_then_delete(tmp_path: Path):
    d = tmp_path / "DefInjected" / "GoodwillSituationDef"
    _write(
        d / "GoodwillSituationDef.xml",
        [("Necrophile_All.label", "necrophile", "恋尸癖")],
    )
    _write(
        d / "MemeCompatibility_Sex.xml",
        [("Necrophile_All.label", "necrophile", "necrophile")],
        decl='<?xml version="1.0" encoding="utf-8"?>',
    )
    st = resolve_aggregated_definjected_dir(d)
    assert st["deleted_agg"] == 1
    assert st["migrated_keys"] >= 1
    assert not (d / "GoodwillSituationDef.xml").exists()
    text = (d / "MemeCompatibility_Sex.xml").read_text(encoding="utf-8")
    assert "恋尸癖" in text
    assert "Necrophile_All.label" in text
