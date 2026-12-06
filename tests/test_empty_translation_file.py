"""空翻译文件删除相关辅助函数测试"""
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).parent.parent))

from extract.workflow.manager import _language_data_has_keys, _remove_empty_parents


def test_language_data_has_keys_ignores_comments():
    root = ET.Element("LanguageData")
    root.append(ET.Comment("EN: hello"))
    assert _language_data_has_keys(root) is False
    ET.SubElement(root, "Foo.label").text = "条"
    assert _language_data_has_keys(root) is True


def test_remove_empty_parents_stops_at_base(tmp_path: Path):
    base = tmp_path / "DefInjected"
    leaf = base / "ThingDef"
    leaf.mkdir(parents=True)
    _remove_empty_parents(leaf, stop_at=base)
    assert not leaf.exists()
    assert base.exists()


def test_remove_empty_parents_keeps_nonempty(tmp_path: Path):
    base = tmp_path / "DefInjected"
    leaf = base / "ThingDef"
    leaf.mkdir(parents=True)
    (leaf / "keep.xml").write_text("<LanguageData/>", encoding="utf-8")
    _remove_empty_parents(leaf, stop_at=base)
    assert leaf.exists()
    assert (leaf / "keep.xml").exists()
