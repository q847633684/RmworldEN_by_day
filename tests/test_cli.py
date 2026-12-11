"""测试命令行非交互入口与汉化包校验"""
import builtins
import json
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from batch.checks import check_chinese_translations  # noqa: E402


def _write_keyed(path: Path, entries: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f"<{k}>{v}</{k}>" for k, v in entries.items())
    path.write_text(
        f'<?xml version="1.0" encoding="utf-8"?><LanguageData>{body}</LanguageData>',
        encoding="utf-8",
    )


def test_check_reports_duplicates_and_parse_errors(tmp_path):
    keyed = tmp_path / "Languages" / "ChineseSimplified" / "Keyed"
    _write_keyed(keyed / "a.xml", {"K1": "甲", "Same": "一样"})
    _write_keyed(keyed / "b.xml", {"K1": "乙", "Same": "一样"})
    (keyed / "bad.xml").write_text("<LanguageData><Oops></LanguageData>", encoding="utf-8")

    report = check_chinese_translations(str(tmp_path), language="ChineseSimplified")

    assert report["ok"] is False
    assert len(report["parse_errors"]) == 1
    assert report["parse_errors"][0]["file"].endswith("bad.xml")
    assert report["duplicate_keys_same_value"] == 1
    assert report["duplicate_keys_different_value_count"] == 1
    assert report["duplicate_keys_different_value"][0]["key"] == "K1"


def test_check_ok_when_clean(tmp_path):
    keyed = tmp_path / "Languages" / "ChineseSimplified" / "Keyed"
    _write_keyed(keyed / "a.xml", {"K1": "甲"})

    report = check_chinese_translations(str(tmp_path), language="ChineseSimplified")

    assert report["ok"] is True
    assert report["parse_errors"] == []
    assert report["duplicate_keys_different_value_count"] == 0


def test_safe_input_refused_in_noninteractive_mode():
    """命令行模式下 input() 必须报错，而不是阻塞或静默返回默认值"""
    import cli
    from utils.interaction import safe_input

    original = builtins.input
    try:
        cli._setup_noninteractive()
        with pytest.raises(cli.NonInteractiveError):
            safe_input("请输入")
    finally:
        builtins.input = original


def test_cli_json_stdout_is_pure_json(tmp_path):
    """--json 模式 stdout 只能是 JSON，日志与提示应走 stderr"""
    root = tmp_path / "pack"
    _write_keyed(root / "ModA" / "Languages" / "ChineseSimplified" / "Keyed" / "a.xml", {"K1": "甲"})

    proc = subprocess.run(
        [sys.executable, "cli.py", "aggregate", "--root", str(root), "--check", "--json"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )

    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True
    assert payload["keyed_files"] == 1
    assert payload["check"]["xml_files"] == 1


def test_cli_missing_root_returns_error_json(tmp_path):
    proc = subprocess.run(
        [sys.executable, "cli.py", "aggregate", "--root", str(tmp_path / "missing"), "--json"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )

    assert proc.returncode == 1
    payload = json.loads(proc.stdout)
    assert payload["ok"] is False
    assert "不存在" in payload["error"]


def test_cli_check_and_cleanup_and_resolve(tmp_path):
    root = tmp_path / "pack"
    keyed_file = root / "Languages" / "ChineseSimplified" / "Keyed" / "a.xml"
    keyed_file.parent.mkdir(parents=True, exist_ok=True)
    keyed_file.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<LanguageData>\n"
        "  <!-- 过时key，需删除 -->\n"
        "  <OldKey>旧</OldKey>\n"
        "  <KeepKey>保留</KeepKey>\n"
        "</LanguageData>\n",
        encoding="utf-8",
    )

    # cleanup-keys
    proc = subprocess.run(
        [sys.executable, "cli.py", "cleanup-keys", "--root", str(root), "--json"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    p = json.loads(proc.stdout)
    assert p["ok"] is True
    assert p["deleted_entries"] == 1
    assert p["modified_files"] == 1

    # check
    proc = subprocess.run(
        [sys.executable, "cli.py", "check", "--root", str(root), "--json"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    p = json.loads(proc.stdout)
    assert p["ok"] is True
    assert p["xml_files"] == 1

    # resolve-definjected (empty/no-op)
    proc = subprocess.run(
        [sys.executable, "cli.py", "resolve-definjected", "--root", str(root), "--json"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    p = json.loads(proc.stdout)
    assert p["ok"] is True
    assert p["deleted_agg"] == 0


def test_cli_migrate(tmp_path):
    old_dir = tmp_path / "old"
    new_dir = tmp_path / "new"
    _write_keyed(old_dir / "Languages" / "ChineseSimplified" / "Keyed" / "a.xml", {"K1": "旧中文"})
    _write_keyed(new_dir / "Languages" / "ChineseSimplified" / "Keyed" / "a.xml", {"K1": "English"})

    proc = subprocess.run(
        [
            sys.executable,
            "cli.py",
            "migrate",
            "--old-dirs",
            str(old_dir),
            "--new-dir",
            str(new_dir),
            "--json",
        ],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    p = json.loads(proc.stdout)
    assert p["ok"] is True
    assert p["updated_files"] == 1
    assert "旧中文" in (new_dir / "Languages" / "ChineseSimplified" / "Keyed" / "a.xml").read_text(encoding="utf-8")


def test_cli_check_zero_xml_is_false_and_recursive_finds_version_dir(tmp_path):
    """未汇总的目录直接 check 不能假绿灯；加 --recursive 能扫描版本目录"""
    root = tmp_path / "pack"
    _write_keyed(root / "1.7" / "ModA" / "Languages" / "ChineseSimplified" / "Keyed" / "a.xml", {"K1": "甲"})

    proc_non_rec = subprocess.run(
        [sys.executable, "cli.py", "check", "--root", str(root), "--json"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc_non_rec.returncode == 1
    p0 = json.loads(proc_non_rec.stdout)
    assert p0["ok"] is False
    assert p0["xml_files"] == 0
    assert p0["warning"]

    proc_rec = subprocess.run(
        [sys.executable, "cli.py", "check", "--root", str(root), "--recursive", "--json"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc_rec.returncode == 0, proc_rec.stderr
    p1 = json.loads(proc_rec.stdout)
    assert p1["ok"] is True
    assert p1["xml_files"] == 1


def test_cli_arg_error_emits_json_when_flag_present():
    proc = subprocess.run(
        [sys.executable, "cli.py", "aggregate", "--json"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc.returncode == 2
    p = json.loads(proc.stdout)
    assert p["ok"] is False
    assert p["exit_code"] == 2
    assert "--root" in p["error"]

