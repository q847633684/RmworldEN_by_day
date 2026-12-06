"""XML 注释不得含 '--'，否则破坏 LanguageData。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.utils import sanitize_xml_comment


def test_triple_dash_en_comment():
    # 曾写成 <!--EN: Bra size: ---> 直接破档
    assert "--" not in sanitize_xml_comment("Bra size: ---")
    assert not sanitize_xml_comment("Bra size: ---").endswith("-")


def test_arrow_in_history():
    h = "原英文: 'Bra size: --' -> 新英文: 'Depth: {0}'"
    s = sanitize_xml_comment(h)
    assert "--" not in s


def test_sanitize_xml_name_strips_cjk_parens():
    from extract.utils.language_xml_io import sanitize_xml_name

    assert "（" not in sanitize_xml_name(
        "Opinion_Anus_Negative_Abyssal（恶魔肛门）.label"
    )
    assert sanitize_xml_name("Opinion_Anus_Negative_Abyssal（恶魔肛门）.label").startswith(
        "Opinion_Anus_Negative_Abyssal"
    )
