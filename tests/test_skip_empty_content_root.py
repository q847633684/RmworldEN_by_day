"""空内容根跳过 / 仅 Keyed 根不保留 DefInjected"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from extract.workflow.handler import (
    _filter_extractable_root_groups,
    _prune_output_definjected,
)
from extract.workflow.manager import (
    content_root_has_extractable_source,
    inspect_content_root_sources,
)


def test_inspect_root_with_only_foreign_languages():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "Languages" / "Japanese" / "DefInjected").mkdir(parents=True)
        (root / "Languages" / "Japanese" / "DefInjected" / "ThingDef.xml").write_text(
            "<LanguageData/>", encoding="utf-8"
        )
        kinds = inspect_content_root_sources(str(root), "English")
        assert kinds == {"defs": False, "keyed": False, "definjected": False}
        assert not content_root_has_extractable_source(str(root), "English")


def test_inspect_root_with_defs_or_english_keyed():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "Defs").mkdir()
        assert content_root_has_extractable_source(str(root), "English")
        kinds = inspect_content_root_sources(str(root), "English")
        assert kinds["defs"] is True

        root2 = Path(d) / "keyed_only"
        (root2 / "Languages" / "English" / "Keyed").mkdir(parents=True)
        (root2 / "Languages" / "English" / "Keyed" / "Keys.xml").write_text(
            "<LanguageData/>", encoding="utf-8"
        )
        k2 = inspect_content_root_sources(str(root2), "English")
        assert k2["keyed"] is True and k2["defs"] is False
        assert content_root_has_extractable_source(str(root2), "English")


def test_filter_extractable_root_groups_skips_empty():
    with tempfile.TemporaryDirectory() as d:
        empty = Path(d) / "empty"
        empty.mkdir()
        (empty / "Languages" / "Dutch" / "Keyed").mkdir(parents=True)
        (empty / "Languages" / "Dutch" / "Keyed" / "a.xml").write_text(
            "<LanguageData/>", encoding="utf-8"
        )
        good = Path(d) / "good"
        (good / "Defs").mkdir(parents=True)
        groups = [
            ([str(empty)], ""),
            ([str(good)], "1.6"),
        ]
        filtered = _filter_extractable_root_groups(groups, "English")
        assert len(filtered) == 1
        assert filtered[0][1] == "1.6"


def test_prune_output_definjected_keeps_keyed():
    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        lang = out / "Languages" / "ChineseSimplified"
        (lang / "DefInjected" / "ThingDef").mkdir(parents=True)
        (lang / "DefInjected" / "ThingDef" / "a.xml").write_text(
            "<LanguageData/>", encoding="utf-8"
        )
        (lang / "Keyed").mkdir(parents=True)
        (lang / "Keyed" / "Keys.xml").write_text("<LanguageData/>", encoding="utf-8")
        assert _prune_output_definjected(str(out), "ChineseSimplified")
        assert not (lang / "DefInjected").exists()
        assert (lang / "Keyed" / "Keys.xml").is_file()
