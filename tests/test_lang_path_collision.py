"""同名翻译路径碰撞与 Keyed 导出路径测试"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.lang_path_collision import (
    find_duplicate_basenames,
    merge_groups_by_output_path,
    normalize_definjected_rel,
    normalize_keyed_rel,
)
from extract.core.exporters.keyed import KeyedExporter


def test_normalize_keyed_keeps_subdir():
    assert normalize_keyed_rel("Sub/Keys.xml") == "Sub/Keys.xml"
    assert normalize_keyed_rel(r"Languages\English\Keyed\Sub\Keys.xml") == "Sub/Keys.xml"
    assert normalize_keyed_rel("Keys.xml") == "Keys.xml"


def test_normalize_definjected_slash():
    assert normalize_definjected_rel(r"ThingDef\ThingDef.xml") == "ThingDef/ThingDef.xml"
    assert (
        normalize_definjected_rel("Languages/ChineseSimplified/DefInjected/ThingDef/A.xml")
        == "ThingDef/A.xml"
    )


def test_merge_groups_same_basename_different_subdir():
    groups = {
        "A/Keys.xml": [("k1", "t1", "tag")],
        "B/Keys.xml": [("k2", "t2", "tag")],
    }
    merged = merge_groups_by_output_path(
        groups,
        normalize_path=normalize_keyed_rel,
        item_key=lambda it: it[0],
    )
    assert set(merged) == {"A/Keys.xml", "B/Keys.xml"}
    assert len(merged["A/Keys.xml"]) == 1
    assert len(merged["B/Keys.xml"]) == 1


def test_merge_groups_collision_merges_keys():
    collisions = []
    groups = {
        "Keys.xml": [("k1", "t1", "tag")],
        "keyed/Keys.xml": [("k2", "t2", "tag")],
    }
    merged = merge_groups_by_output_path(
        groups,
        normalize_path=normalize_keyed_rel,
        item_key=lambda it: it[0],
        on_collision=lambda out, src, first: collisions.append((out, src, first)),
    )
    assert list(merged.keys()) == ["Keys.xml"]
    keys = {it[0] for it in merged["Keys.xml"]}
    assert keys == {"k1", "k2"}
    assert collisions


def test_find_duplicate_basenames():
    dups = find_duplicate_basenames(
        ["ThingDef/A.xml", "Other/A.xml", "ThingDef/B.xml"]
    )
    assert "a.xml" in dups
    assert "b.xml" not in dups


def test_keyed_exporter_preserves_subdir(tmp_path: Path):
    class _DummyLang:
        def get_language_subdir(self, output_dir, language, sub):
            p = Path(output_dir) / "Languages" / language / sub
            p.mkdir(parents=True, exist_ok=True)
            return p

        def get_default_cn_language(self):
            return "ChineseSimplified"

    class _DummyConfig:
        language_config = _DummyLang()

    # BaseExporter may need more config - use real UserConfig if available
    try:
        from user_config import UserConfigManager

        config = UserConfigManager.get_instance()
    except Exception:
        config = None

    exp = KeyedExporter(config)
    # 直接测内部路径逻辑：不同子目录同 basename 不应落到同一文件
    data = [
        ("KeyA", "A", "tag", "ModA/Keys.xml", "A"),
        ("KeyB", "B", "tag", "ModB/Keys.xml", "B"),
    ]
    out = tmp_path / "mod"
    out.mkdir()
    language = "ChineseSimplified"
    if config is not None:
        language = config.language_config.get_default_cn_language()
    exp.export_keyed_template(str(out), language, data)
    keyed = out / "Languages" / language / "Keyed"
    assert (keyed / "ModA" / "Keys.xml").is_file()
    assert (keyed / "ModB" / "Keys.xml").is_file()
    # 旧行为只会留下一个 Keys.xml
    assert not (keyed / "Keys.xml").exists() or (
        (keyed / "ModA" / "Keys.xml").exists()
        and (keyed / "ModB" / "Keys.xml").exists()
    )
