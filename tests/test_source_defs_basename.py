"""DefInjected 文件名必须保留源 Defs basename，禁止聚合成 DefType.xml"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from extract.workflow.rel_path_converter import (
    convert_def_to_defs_by_type,
    normalize_input_rel_path_for_merge,
    source_defs_basename,
)


def test_source_basename_keeps_abilities():
    assert source_defs_basename("Achievements/Abilities.xml", "AchievementsExpanded.AchievementDef") == "Abilities.xml"


def test_source_basename_not_def_type_xml():
    name = source_defs_basename("", "AchievementsExpanded.AchievementDef")
    assert name != "AchievementsExpanded.AchievementDef.xml"
    assert name.endswith(".xml")


def test_convert_keeps_split_files():
    items = [
        (
            "AchievementsExpanded.AchievementDef/Foo.label",
            "Foo",
            "label",
            "Achievements/Abilities.xml",
            "Foo",
            "AchievementsExpanded.AchievementDef",
        ),
        (
            "AchievementsExpanded.AchievementDef/Bar.label",
            "Bar",
            "label",
            "Achievements/Building.xml",
            "Bar",
            "AchievementsExpanded.AchievementDef",
        ),
    ]
    out = convert_def_to_defs_by_type(items)
    paths = {x[3] for x in out}
    assert paths == {
        "AchievementsExpanded.AchievementDef/Abilities.xml",
        "AchievementsExpanded.AchievementDef/Building.xml",
    }


def test_normalize_merge_logic_paths():
    items = [
        (
            "AchievementsExpanded.AchievementDef/Foo.label",
            "Foo",
            "label",
            "Achievements/Abilities.xml",
            "Foo",
            "AchievementsExpanded.AchievementDef",
        )
    ]
    out = normalize_input_rel_path_for_merge(items)
    assert out[0][3] == "AchievementsExpanded.AchievementDef/Abilities.xml"
