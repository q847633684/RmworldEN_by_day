"""测试未翻译条目的扫描 / 分片 / 回写（batch.untranslated）"""
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from batch.untranslated import apply_translations, lint_translation, scan_untranslated, _to_raw  # noqa: E402


def _make_pack(root: Path) -> Path:
    """生成一个带 BOM + CRLF 的版本目录结构，其中包含英文、已翻译、顶层副本三类条目。"""
    base = root / "1.7" / "Mod A" / "Languages" / "ChineseSimplified" / "DefInjected" / "Thing"
    base.mkdir(parents=True)
    content = (
        '<?xml version="1.0" encoding="utf-8"?>\r\n'
        "<LanguageData>\r\n"
        "  <!-- comment -->\r\n"
        "  <Thing.label>Fancy Chair</Thing.label>\r\n"
        "  <Thing.desc>已经翻译</Thing.desc>\r\n"
        "  <Thing.tip>Rock &amp; Roll</Thing.tip>\r\n"
        "</LanguageData>\r\n"
    )
    (base / "Chairs.xml").write_bytes(b"\xef\xbb\xbf" + content.encode("utf-8"))

    top = root / "Languages" / "ChineseSimplified" / "Keyed"
    top.mkdir(parents=True)
    (top / "copy.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<LanguageData>\n  <Dup>Dup</Dup>\n</LanguageData>\n',
        encoding="utf-8",
    )
    return root


def test_scan_finds_only_untranslated_and_skips_top_level(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    work = tmp_path / "work"

    summary = scan_untranslated(str(pack), str(work))

    assert summary["untranslated_total"] == 1 + 1  # Thing.label + Thing.tip (en "Rock &amp; Roll")
    assert (work / "all.json").is_file()
    assert (work / "todo_00.tsv").is_file()
    todo_lines = (work / "todo_00.tsv").read_text(encoding="utf-8").strip().splitlines()
    assert todo_lines[0].split("\t")[1] == "Thing.label"
    assert todo_lines[0].split("\t")[2] == "Fancy Chair"


def test_scan_refuses_to_overwrite_without_force(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    work = tmp_path / "work"
    scan_untranslated(str(pack), str(work))
    with pytest.raises(FileExistsError):
        scan_untranslated(str(pack), str(work))
    scan_untranslated(str(pack), str(work), force=True)


def test_apply_dry_run_writes_nothing(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    work = tmp_path / "work"
    scan_untranslated(str(pack), str(work))
    (work / "zh_00.tsv").write_text("0\tThing.label\t精致的椅子\n", encoding="utf-8")

    target = pack / "1.7" / "Mod A" / "Languages" / "ChineseSimplified" / "DefInjected" / "Thing" / "Chairs.xml"
    before = target.read_bytes()

    result = apply_translations(str(work), str(pack), apply=False)

    assert result["mode"] == "dry-run"
    assert result["stats"]["changed"] == 1
    assert target.read_bytes() == before


def test_apply_preserves_bom_crlf_and_escapes_and_is_idempotent(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    work = tmp_path / "work"
    scan_untranslated(str(pack), str(work))
    # 三列格式；Thing.tip 的译文含 & 需要转义
    (work / "zh_00.tsv").write_text(
        "0\tThing.label\t精致的椅子\n1\tThing.tip\t摇滚 & 乐\n", encoding="utf-8"
    )

    target = pack / "1.7" / "Mod A" / "Languages" / "ChineseSimplified" / "DefInjected" / "Thing" / "Chairs.xml"

    result = apply_translations(str(work), str(pack), apply=True)

    assert result["ok"] is True
    assert result["stats"]["changed"] == 2
    assert result["backup_dir"] is not None
    raw = target.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # BOM 保留
    text = raw.decode("utf-8-sig")
    assert "\r\n" in text  # CRLF 保留
    assert "<Thing.label>精致的椅子</Thing.label>" in text
    assert "<Thing.tip>摇滚 &amp; 乐</Thing.tip>" in text
    assert (Path(result["backup_dir"]) / "1.7" / "Mod A" / "Languages" / "ChineseSimplified" / "DefInjected" / "Thing" / "Chairs.xml").is_file()

    # 第二次运行：已是该译文，幂等
    again = apply_translations(str(work), str(pack), apply=True)
    assert again["stats"]["changed"] == 0
    assert again["stats"]["already_applied"] == 2
    assert again["ok"] is True


def test_apply_keeps_existing_chinese_without_overwrite(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    work = tmp_path / "work"
    scan_untranslated(str(pack), str(work))
    # 文件已被人工改成另一版中文
    target = pack / "1.7" / "Mod A" / "Languages" / "ChineseSimplified" / "DefInjected" / "Thing" / "Chairs.xml"
    target.write_bytes(target.read_bytes().replace(b"Fancy Chair", "手工改过的椅子".encode("utf-8")))
    (work / "zh_00.tsv").write_text("0\tThing.label\t精致的椅子\n", encoding="utf-8")

    result = apply_translations(str(work), str(pack), apply=True)

    assert result["stats"]["kept_existing"] == 1
    assert result["stats"]["changed"] == 0
    assert result["ok"] is True
    assert "手工改过的椅子" in target.read_bytes().decode("utf-8-sig")


def test_apply_accepts_legacy_two_column_tsv(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    work = tmp_path / "work"
    scan_untranslated(str(pack), str(work))
    (work / "zh_00.tsv").write_text("0\t精致的椅子\n", encoding="utf-8")  # 旧两列格式

    result = apply_translations(str(work), str(pack), apply=False)

    assert result["stats"]["changed"] == 1


def test_to_raw_escapes_bare_amp_and_angle_even_when_entity_present():
    out = _to_raw("r_rule-&gt;A & B <color=#fff>光</color>")
    assert out == "r_rule-&gt;A &amp; B &lt;color=#fff&gt;光&lt;/color&gt;"


def test_apply_blocks_three_col_tsv_with_wrong_tag(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    work = tmp_path / "work"
    scan_untranslated(str(pack), str(work), with_hints=False)
    (work / "zh_00.tsv").write_text("0\tWRONG.tag\t精致的椅子\n", encoding="utf-8")

    target = pack / "1.7" / "Mod A" / "Languages" / "ChineseSimplified" / "DefInjected" / "Thing" / "Chairs.xml"
    before = target.read_bytes()

    result = apply_translations(str(work), str(pack), apply=True)

    assert result["ok"] is False
    assert result["mismatch_count"] == 1
    assert result["mismatches"][0]["reason"] == "TSV_TAG_MISMATCH"
    assert target.read_bytes() == before


def test_lint_translation_catches_red_lines():
    assert lint_translation("Hello {PAWN_nameDef}", "你好 [PAWN_nameDef]")
    assert lint_translation("{PAWN_gender ? he : she}", "{PAWN_gender ？ 他 ： 她}")
    assert lint_translation("Hi", "&lt;color=#fff&gt;你好")
    assert lint_translation("Line1\\nLine2", "第一行/n第二行")
    assert lint_translation("r_name(p=2)-&gt;Sun", "名称(p=2)-&gt;太阳")
    assert lint_translation("Test", "文本.todo")
    assert lint_translation("Hello {PAWN_nameDef} [x]", "你好 {PAWN_nameDef} [x]") == []
    assert lint_translation("r_name(p=2)-&gt;Sun", "r_name(p=2)-&gt;太阳") == []


def test_apply_strict_blocks_write_on_lint_error(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    work = tmp_path / "work"
    scan_untranslated(str(pack), str(work), with_hints=False)
    (work / "zh_00.tsv").write_text("0\tThing.label\t文本.todo\n", encoding="utf-8")

    target = pack / "1.7" / "Mod A" / "Languages" / "ChineseSimplified" / "DefInjected" / "Thing" / "Chairs.xml"
    before = target.read_bytes()

    result = apply_translations(str(work), str(pack), apply=True, strict=True)

    assert result["ok"] is False
    assert result["lint_error_count"] == 1
    assert target.read_bytes() == before


def test_scan_generates_hints_json(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    work = tmp_path / "work"
    summary = scan_untranslated(str(pack), str(work), with_hints=True)
    assert len(summary["hint_files"]) == 1
    assert Path(summary["hint_files"][0]).is_file()
