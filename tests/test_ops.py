"""测试回写报告、备份还原、术语审计、环境自检与新增 CLI 命令"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from batch.untranslated import (  # noqa: E402
    apply_translations,
    render_markdown_report,
    restore_backup,
    scan_untranslated,
)
from glossary.audit import audit_glossary, parse_forbidden_terms  # noqa: E402
from glossary import custom  # noqa: E402


def _make_pack(root: Path) -> Path:
    base = root / "1.7" / "Mod A" / "Languages" / "ChineseSimplified" / "DefInjected" / "Thing"
    base.mkdir(parents=True)
    content = (
        '<?xml version="1.0" encoding="utf-8"?>\r\n'
        "<LanguageData>\r\n"
        "  <Thing.label>Fancy Chair</Thing.label>\r\n"
        "  <Thing.tip>Pawn sits here</Thing.tip>\r\n"
        "</LanguageData>\r\n"
    )
    (base / "Chairs.xml").write_bytes(b"\xef\xbb\xbf" + content.encode("utf-8"))
    return root


def _target(pack: Path) -> Path:
    return pack / "1.7" / "Mod A" / "Languages" / "ChineseSimplified" / "DefInjected" / "Thing" / "Chairs.xml"


# ---------------------------------------------------------------------------
# 回写报告
# ---------------------------------------------------------------------------


def test_apply_result_contains_changes_and_report_renders(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    work = tmp_path / "work"
    scan_untranslated(str(pack), str(work), with_hints=False)
    (work / "zh_00.tsv").write_text("0\tThing.label\t精致的椅子\n1\tThing.tip\t棋子坐这里\n", encoding="utf-8")

    result = apply_translations(str(work), str(pack), apply=False)
    assert len(result["changes"]) == 2
    assert result["changes"][0]["zh"] == "精致的椅子"

    md = render_markdown_report({**result, "changes": result["changes"]})
    assert "# 翻译回写报告" in md
    assert "精致的椅子" in md
    assert "改动明细（共 2 条）" in md


def test_blocked_reason_is_reported_for_tag_mismatch(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    work = tmp_path / "work"
    scan_untranslated(str(pack), str(work), with_hints=False)
    (work / "zh_00.tsv").write_text("0\tWRONG.tag\t精致的椅子\n", encoding="utf-8")

    result = apply_translations(str(work), str(pack), apply=True)
    assert result["ok"] is False
    assert result["written_files"] == 0
    assert "tag" in result["blocked_reason"]


# ---------------------------------------------------------------------------
# 备份还原
# ---------------------------------------------------------------------------


def test_restore_roundtrip(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    work = tmp_path / "work"
    scan_untranslated(str(pack), str(work), with_hints=False)
    original = _target(pack).read_bytes()
    (work / "zh_00.tsv").write_text("0\tThing.label\t精致的椅子\n", encoding="utf-8")
    apply_translations(str(work), str(pack), apply=True)
    assert _target(pack).read_bytes() != original

    preview = restore_backup(str(work), str(pack), apply=False)
    assert preview["mode"] == "dry-run"
    assert preview["file_count"] == 1
    assert _target(pack).read_bytes() != original  # 预览不写入

    done = restore_backup(str(work), str(pack), apply=True)
    assert done["restored"] == 1
    assert _target(pack).read_bytes() == original


def test_restore_without_backup_is_error(tmp_path):
    result = restore_backup(str(tmp_path / "work"), str(tmp_path / "pack"))
    assert result["ok"] is False


# ---------------------------------------------------------------------------
# 术语审计
# ---------------------------------------------------------------------------


def test_parse_forbidden_terms_from_note():
    note = "禁用：棋子、典当、当铺；仅国际象棋道具保留「棋子」"
    assert parse_forbidden_terms(note) == ["棋子", "典当", "当铺"]


def test_audit_detects_custom_vs_base_and_self_forbidden(tmp_path):
    custom_path = tmp_path / "custom.yaml"
    base = tmp_path / "base.yaml"
    import yaml

    base.write_text(
        yaml.safe_dump({"cat": {"entries": [{"english": "Pawn", "chinese": "典当"}]}}, allow_unicode=True),
        encoding="utf-8",
    )
    custom.upsert("Pawn", "殖民者（典当）", note="禁用：典当", path=custom_path)

    result = audit_glossary(custom_path=custom_path, base_paths=[base], cache_db_path=tmp_path / "c.db")

    assert result["custom_vs_base_count"] == 1
    assert result["self_forbidden_count"] == 1
    assert result["ok"] is False


def test_audit_work_dir_flags_missing_term_and_forbidden_word(tmp_path):
    custom_path = tmp_path / "custom.yaml"
    custom.upsert("Shuttle", "穿梭机", note="禁用：航天飞机", path=custom_path)

    pack = tmp_path / "pack"
    base = pack / "1.7" / "Mod A" / "Languages" / "ChineseSimplified" / "DefInjected" / "Thing"
    base.mkdir(parents=True)
    (base / "Ship.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<LanguageData>\n  <Ship.label>Shuttle</Ship.label>\n</LanguageData>\n',
        encoding="utf-8",
    )
    work = tmp_path / "work"
    scan_untranslated(str(pack), str(work), with_hints=False)
    (work / "zh_00.tsv").write_text("0\tShip.label\t航天飞机\n", encoding="utf-8")

    result = audit_glossary(
        custom_path=custom_path,
        base_paths=[],
        cache_db_path=tmp_path / "c.db",
        work_dir=str(work),
    )

    reasons = {v["reason"] for v in result["work_violations"]}
    assert "TERM_NOT_USED" in reasons
    assert "FORBIDDEN_TERM_USED" in reasons
    assert result["ok"] is False


# ---------------------------------------------------------------------------
# CLI 契约
# ---------------------------------------------------------------------------


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "cli.py", *args],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
    )


def test_cli_doctor_json_contract():
    proc = _run_cli("doctor", "--json")
    payload = json.loads(proc.stdout)
    assert payload["command"] == "doctor"
    assert isinstance(payload["checks"], list) and payload["checks"]
    assert {c["status"] for c in payload["checks"]} <= {"ok", "warn", "fail"}
    assert proc.returncode == (0 if payload["ok"] else 1)


def test_cli_restore_dry_run_and_report(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    work = tmp_path / "work"
    scan_untranslated(str(pack), str(work), with_hints=False)
    (work / "zh_00.tsv").write_text("0\tThing.label\t精致的椅子\n", encoding="utf-8")
    report = tmp_path / "report.md"

    proc = _run_cli(
        "apply-tsv", "--work-dir", str(work), "--root", str(pack), "--report", str(report), "--json"
    )
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True
    assert payload["change_count"] == 1
    assert report.is_file()
    assert "精致的椅子" in report.read_text(encoding="utf-8")

    _run_cli("apply-tsv", "--work-dir", str(work), "--root", str(pack), "--apply", "--json")
    proc2 = _run_cli("restore", "--work-dir", str(work), "--root", str(pack), "--json")
    payload2 = json.loads(proc2.stdout)
    assert payload2["mode"] == "dry-run"
    assert payload2["file_count"] == 1


def test_cli_glossary_audit_json_contract():
    proc = _run_cli("glossary", "audit", "--json")
    payload = json.loads(proc.stdout)
    assert payload["command"] == "glossary"
    assert payload["action"] == "audit"
    assert "custom_vs_base_count" in payload


@pytest.mark.parametrize(
    "cmd",
    [
        ["translate", "--help"],
        ["restore-placeholders", "--help"],
        ["repair", "--help"],
        ["restore", "--help"],
        ["doctor", "--help"],
    ],
)
def test_cli_new_commands_have_help(cmd):
    proc = _run_cli(*cmd)
    assert proc.returncode == 0
