"""输出根下嵌套 Languages 应被识别，避免批量误判 new。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from extract.workflow.interaction import InteractionManager


def test_detect_nested_output_languages(tmp_path: Path):
    nested = (
        tmp_path
        / "1.6 Content"
        / "Languages"
        / "ChineseSimplified"
        / "DefInjected"
        / "HediffDef"
    )
    nested.mkdir(parents=True)
    (nested / "a.xml").write_text(
        "<?xml version='1.0' encoding='UTF-8'?>\n"
        "<LanguageData>\n  <x>中文</x>\n</LanguageData>\n",
        encoding="utf-8",
    )
    im = InteractionManager()
    st = im._detect_language_directories(
        str(tmp_path), "ChineseSimplified", for_output=True
    )
    assert st["has_definjected"] is True


def test_detect_empty_output_root(tmp_path: Path):
    im = InteractionManager()
    st = im._detect_language_directories(
        str(tmp_path), "ChineseSimplified", for_output=True
    )
    assert st["has_definjected"] is False
    assert st["has_keyed"] is False
