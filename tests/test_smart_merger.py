"""测试 extract.utils.merger.SmartMerger"""
import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from extract.utils import SmartMerger


def test_normalize_tuple_quad():
    """四元组补齐为五元组"""
    m = SmartMerger(
        [("k1", "t1", "tag", "path")],
        []
    )
    assert m.input_data[0] == ("k1", "t1", "tag", "path", "t1")


def test_normalize_tuple_penta():
    """五元组保持"""
    m = SmartMerger(
        [("k1", "t1", "tag", "path", "en1")],
        []
    )
    assert m.input_data[0] == ("k1", "t1", "tag", "path", "en1")


def test_smart_merge_empty_output():
    """输入有数据、输出为空 -> 全部新增"""
    inp = [("key1", "中文1", "tag", "p", "en1")]
    out = []
    merged, stats = SmartMerger.smart_merge_translations(inp, out)
    assert len(merged) == 1
    assert merged[0][0] == "key1"
    assert stats.get("new_count", 0) >= 1


def test_smart_merge_empty_input():
    """输入为空时，输出优先策略保留输出数据"""
    inp = []
    out = [("key1", "old", "tag", "p", "en1", "")]
    merged, stats = SmartMerger.smart_merge_translations(inp, out)
    # output_priority 下输出数据会被保留
    assert len(merged) == 1
    assert merged[0][0] == "key1"


def test_plural_def_folder_migrates_zh():
    """ThingDefs/ 旧目录 vs ThingDef/ 新 Class：按裸 key 迁入中文，避免英文化"""
    inp = [
        (
            "ThingDef/Bed.label",
            "bed",
            "label",
            "ThingDef/Items_WhoreBeds.xml",
            "bed",
        )
    ]
    out = [
        (
            "ThingDefs/Bed.label",
            "床",
            "label",
            "ThingDefs/Items_WhoreBeds.xml",
            "bed",
        )
    ]
    merged, stats = SmartMerger.smart_merge_translations(
        inp, out, match_by_rel_path=True, strip_def_type_from_key=True
    )
    assert stats.get("migrated_count") == 1
    assert stats.get("new_count") == 0
    new_items = [m for m in merged if m[3] == "ThingDef/Items_WhoreBeds.xml"]
    assert len(new_items) == 1
    assert new_items[0][1] == "床"


def test_path_rename_migrates_zh_and_marks_old_outdated():
    """同 key 仅文件名变化：旧中文迁入新路径，旧路径标删除"""
    key = "ThingDef/Cat.label"
    inp = [(key, "Cat", "label", "ThingDef/Races_Cats.xml", "Cat")]
    out = [(key, "猫", "label", "ThingDef/ThingDef.xml", "Cat")]
    merged, stats = SmartMerger.smart_merge_translations(
        inp,
        out,
        match_by_rel_path=True,
        strip_def_type_from_key=True,
    )
    by_path = {}
    for item in merged:
        by_path.setdefault(item[3], []).append(item)

    new_items = by_path["ThingDef/Races_Cats.xml"]
    old_items = by_path["ThingDef/ThingDef.xml"]
    assert len(new_items) == 1
    assert new_items[0][0] == "Cat.label"
    assert new_items[0][1] == "猫"
    assert "已迁入原译文" in (new_items[0][5] or "")
    assert len(old_items) == 1
    assert "过时key，需删除" in (old_items[0][5] or "")
    assert stats.get("migrated_count") == 1
    assert stats.get("new_count") == 0
    assert stats.get("outdated_count") == 1


def test_path_rename_true_new_key_still_added():
    """无旧译文可迁时仍按新增处理"""
    inp = [("ThingDef/Dog.label", "Dog", "label", "ThingDef/Dogs.xml", "Dog")]
    out = [("ThingDef/Cat.label", "猫", "label", "ThingDef/ThingDef.xml", "Cat")]
    merged, stats = SmartMerger.smart_merge_translations(
        inp, out, match_by_rel_path=True, strip_def_type_from_key=True
    )
    assert stats.get("new_count") == 1
    assert stats.get("migrated_count") == 0
    assert stats.get("outdated_count") == 1
    added = [m for m in merged if "新增于" in (m[5] or "")]
    assert len(added) == 1
    assert added[0][1] == "Dog"


def test_same_path_unchanged_not_migrated():
    """路径未变且英文未变：计为不变，不走迁移"""
    key = "ThingDef/Cat.label"
    # 输入来自 Defs（text=英文）；输出为已有译文（text=中文, en=英文）
    inp = [(key, "Cat", "label", "ThingDef/Races_Cats.xml", "Cat")]
    out = [(key, "猫", "label", "ThingDef/Races_Cats.xml", "Cat")]
    merged, stats = SmartMerger.smart_merge_translations(
        inp,
        out,
        include_unchanged=True,
        match_by_rel_path=True,
        strip_def_type_from_key=True,
    )
    assert stats.get("unchanged_count") == 1
    assert stats.get("migrated_count") == 0
    assert len(merged) == 1
    assert merged[0][1] == "猫"


def test_en_source_updated_keeps_chinese_body():
    """英文源变更时保留中文正文，只刷新 EN，避免 Keyed 被整文件英文化"""
    inp = [("AgeImpactor", "Age:", "AgeImpactor", "RimJobWorldKeys.xml", "Age:")]
    out = [("AgeImpactor", "年龄：", "AgeImpactor", "RimJobWorldKeys.xml", "Age (old):")]
    merged, stats = SmartMerger.smart_merge_translations(inp, out)
    assert stats.get("updated_count") == 1
    assert len(merged) == 1
    assert merged[0][1] == "年龄："
    assert merged[0][4] == "Age:"
    assert "英文源已更新" in (merged[0][5] or "")
    assert "原译文" in (merged[0][5] or "")


def test_keyed_output_only_marked_outdated_for_delete():
    """Keyed 输出独有 key 必须标「过时需删除」（不能因不在 translation_fields 而残留）"""
    inp = [("KeepMe", "Keep", "KeepMe", "Keys.xml", "Keep")]
    out = [
        ("KeepMe", "保留", "KeepMe", "Keys.xml", "Keep"),
        ("GoneKey", "已废", "GoneKey", "Keys.xml", "Gone"),
    ]
    merged, stats = SmartMerger.smart_merge_translations(inp, out)
    assert stats.get("outdated_count") == 1
    gone = [m for m in merged if m[0] == "GoneKey"]
    assert len(gone) == 1
    assert "过时key，需删除" in (gone[0][5] or "")
    assert "谨慎删除" not in (gone[0][5] or "")
