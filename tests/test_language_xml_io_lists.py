"""LanguageData flat_with_li 列表解析/写回与聚合迁入。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from extract.sync_to_zh_pack import resolve_aggregated_definjected_dir
from extract.utils.language_xml_io import (
    apply_updates_to_entries,
    parse_language_xml_entries,
    write_language_data,
)


def test_parse_and_write_roundtrip_list(tmp_path: Path):
    src = tmp_path / "a.xml"
    src.write_text(
        "\n".join(
            [
                "<?xml version='1.0' encoding='UTF-8'?>",
                "<LanguageData>",
                "  <!--EN: female animal sex chat-->",
                "  <AnimalSexTameChatFemale.label>女性动物性爱聊天</AnimalSexTameChatFemale.label>",
                "  <AnimalSexTameChatFemale.logRulesInitiator.rulesStrings>",
                "    <!--EN: genact->gently touched-->",
                "    <li>genact-&gt;轻轻地碰触</li>",
                "    <!--EN: genact->gently caressed-->",
                "    <li>genact-&gt;轻轻地抚摸</li>",
                "  </AnimalSexTameChatFemale.logRulesInitiator.rulesStrings>",
                "</LanguageData>",
                "",
            ]
        ),
        encoding="utf-8",
    )
    mp = parse_language_xml_entries(src)
    assert mp["AnimalSexTameChatFemale.label"][0] == "女性动物性爱聊天"
    assert (
        mp["AnimalSexTameChatFemale.logRulesInitiator.rulesStrings.0"][0]
        == "genact->轻轻地碰触"
    )
    assert (
        mp["AnimalSexTameChatFemale.logRulesInitiator.rulesStrings.1"][0]
        == "genact->轻轻地抚摸"
    )
    assert "li" not in mp

    out = tmp_path / "out.xml"
    write_language_data(out, mp)
    text = out.read_text(encoding="utf-8")
    assert "<AnimalSexTameChatFemale.logRulesInitiator.rulesStrings>" in text
    assert "<li>genact-&gt;轻轻地碰触</li>" in text
    assert "女性动物性爱聊天" in text
    # 不应出现裸 li 或拍扁的 .0 标签
    assert "</LanguageData>" in text
    assert "rulesStrings.0" not in text


def test_skip_orphan_root_li(tmp_path: Path):
    src = tmp_path / "bad.xml"
    src.write_text(
        "\n".join(
            [
                "<?xml version='1.0' encoding='UTF-8'?>",
                "<LanguageData>",
                "  <!--EN: label-->",
                "  <Foo.label>中文</Foo.label>",
                "  <!--EN: orphan-->",
                "  <li>orphan</li>",
                "</LanguageData>",
                "",
            ]
        ),
        encoding="utf-8",
    )
    mp = parse_language_xml_entries(src)
    assert mp["Foo.label"][0] == "中文"
    assert "li" not in mp
    assert not any(k.endswith(".0") for k in mp)


def test_apply_updates_preserves_lists(tmp_path: Path):
    src = tmp_path / "a.xml"
    write_language_data(
        src,
        {
            "Foo.label": ("旧标签", "label"),
            "Foo.rulesStrings.0": ("旧0", "en0"),
            "Foo.rulesStrings.1": ("旧1", "en1"),
        },
    )
    base = parse_language_xml_entries(src)
    updated = apply_updates_to_entries(
        base,
        [
            ("Foo.label", "新标签", "label", "a.xml", "label", "更新于2026"),
            ("Foo.rulesStrings.0", "新0", "li", "a.xml", "en0", "更新于2026"),
        ],
    )
    assert updated["Foo.label"][0] == "新标签"
    assert updated["Foo.rulesStrings.0"][0] == "新0"
    assert updated["Foo.rulesStrings.1"][0] == "旧1"


def test_resolve_agg_migrates_list_chinese(tmp_path: Path):
    d = tmp_path / "DefInjected" / "InteractionDef"
    write_language_data(
        d / "InteractionDef.xml",
        {
            "AnimalSexTameChatFemale.label": ("女性动物性爱聊天", "female animal sex chat"),
            "AnimalSexTameChatFemale.logRulesInitiator.rulesStrings.0": (
                "genact->轻轻地碰触",
                "genact->gently touched",
            ),
            "AnimalSexTameChatFemale.logRulesInitiator.rulesStrings.1": (
                "genact->轻轻地抚摸",
                "genact->gently caressed",
            ),
        },
    )
    write_language_data(
        d / "Interactions_SexTameFemale.xml",
        {
            "AnimalSexTameChatFemale.label": (
                "female animal sex chat",
                "female animal sex chat",
            ),
            "AnimalSexTameChatFemale.logRulesInitiator.rulesStrings.0": (
                "genact->gently touched",
                "genact->gently touched",
            ),
            "AnimalSexTameChatFemale.logRulesInitiator.rulesStrings.1": (
                "genact->gently caressed",
                "genact->gently caressed",
            ),
        },
    )
    st = resolve_aggregated_definjected_dir(d)
    assert st["deleted_agg"] == 1
    assert st["migrated_keys"] >= 2
    assert not (d / "InteractionDef.xml").exists()
    text = (d / "Interactions_SexTameFemale.xml").read_text(encoding="utf-8")
    assert "女性动物性爱聊天" in text
    assert "轻轻地碰触" in text
    assert "轻轻地抚摸" in text
    assert "<AnimalSexTameChatFemale.logRulesInitiator.rulesStrings>" in text
    assert "<li>" in text
