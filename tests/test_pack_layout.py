"""测试 LoadFolders 整合包结构工具：审计、同名冲突改名、死副本合并、sync 目标映射"""
import json
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from batch.pack_layout import (  # noqa: E402
    audit_pack,
    build_loaded_index,
    derive_zh_folder,
    load_collision_lookup,
    map_collision_target,
    merge_lang_tree,
    parse_load_folders,
    redirect_to_loaded,
    resolve_filename_collisions,
)

LANG = "ChineseSimplified"

LOAD_FOLDERS = """<?xml version="1.0" encoding="utf-8"?>
<loadFolders>
  <v1.6>
    <li IfModActive="a.pkg">1.6/ModA</li>
    <li IfModActive="b.pkg">1.6/ModB</li>
    <li IfModActive="x.dlc">1.6/ModA/1.6/Sub</li>
    <li IfModActive="c.pkg">1.6/ModC</li>
  </v1.6>
  <v1.7>
    <li IfModActive="a.pkg">1.7/ModA</li>
    <li IfModActive="b.pkg">1.6/ModB</li>
    <li IfModActive="x.dlc">1.7/ModA/1.6/Sub</li>
    <li IfModActive="d.pkg">1.7/ModA/1.6/Compat</li>
  </v1.7>
</loadFolders>
"""


def _xml(entries: dict) -> str:
    body = "".join(f"  <{k}>{v}</{k}>\n" for k, v in entries.items())
    return f'<?xml version="1.0" encoding="utf-8"?>\n<LanguageData>\n{body}</LanguageData>\n'


def _write(root: Path, rel: str, entries: dict) -> Path:
    p = root.joinpath(*rel.split("/"))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(_xml(entries), encoding="utf-8")
    return p


def _make_pack(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "LoadFolders.xml").write_text(LOAD_FOLDERS, encoding="utf-8")
    _write(root, f"1.6/ModA/Languages/{LANG}/Keyed/Settings.xml", {"K1": "设置一", "K2": "怪癖"})
    _write(root, f"1.6/ModB/Languages/{LANG}/Keyed/Settings.xml", {"K2": "特质", "K3": "设置三"})
    _write(root, f"1.6/ModA/1.6/Sub/Languages/{LANG}/Keyed/Sub.xml", {"S1": "旧子项"})
    _write(root, f"1.6/ModA/Sub/Languages/{LANG}/Keyed/Sub.xml", {"S1": "新子项", "S2": "新增子项"})
    _write(root, f"Languages/{LANG}/Keyed/Settings.xml", {"K1": "设置一"})
    (root / "1.7" / "ModA").mkdir(parents=True)
    (root / "1.7" / "ModA" / "1.6" / "Sub").mkdir(parents=True)
    (root / "1.7" / "ModA" / "1.6" / "Compat").mkdir(parents=True)
    return root


def test_parse_and_derive_zh_folder(tmp_path):
    lf = parse_load_folders(_make_pack(tmp_path / "pack"))
    assert set(lf) == {"1.6", "1.7"}
    assert derive_zh_folder("a.pkg", lf) == "1.7/ModA"
    assert derive_zh_folder("B.PKG", lf) == "1.6/ModB"
    assert derive_zh_folder("x.dlc", lf) is None  # 只是 ModA 的兼容子目录
    assert derive_zh_folder("unknown.pkg", lf) is None


def test_audit_reports_layout_problems(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    result = audit_pack(str(pack), LANG)

    assert result["load_folders"] is True
    assert {"version": "1.6", "path": "1.6/ModC"} in result["missing_on_disk"]
    assert result["root_languages_present"] is True

    orphans = {o["path"]: o for o in result["orphan_lang_trees"]}
    assert f"1.6/ModA/Sub/Languages/{LANG}" in orphans
    assert orphans[f"1.6/ModA/Sub/Languages/{LANG}"]["loaded_counterpart"] == "1.6/ModA/1.6/Sub"
    assert orphans[f"Languages/{LANG}"]["pack_root"] is True

    groups = [g for g in result["same_rel_path_collisions"] if g["version"] == "1.6"]
    assert len(groups) == 1
    assert groups[0]["rel"] == "Keyed/Settings.xml"
    assert groups[0]["shared_keys"] == ["K2"]

    conflict_keys = {c["key"] for c in result["conflicting_keys"]}
    assert conflict_keys == {"K2"}
    assert result["ok"] is False


def test_resolve_collisions_dry_run_then_apply(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    a = pack / f"1.6/ModA/Languages/{LANG}/Keyed/Settings.xml"
    b = pack / f"1.6/ModB/Languages/{LANG}/Keyed/Settings.xml"

    preview = resolve_filename_collisions(str(pack), LANG, apply=False)
    assert preview["rename_count"] == 2
    assert a.is_file() and b.is_file()
    assert not (pack / "collision_map.json").exists()

    done = resolve_filename_collisions(str(pack), LANG, apply=True)
    assert done["rename_count"] == 2
    assert not a.exists() and not b.exists()
    assert (a.parent / "Settings__ModA.xml").is_file()
    assert (b.parent / "Settings__ModB.xml").is_file()

    cmap = json.loads((pack / "collision_map.json").read_text(encoding="utf-8"))
    originals = {(e["content_root"], e["original"], e["renamed"]) for e in cmap["entries"]}
    assert ("1.6/ModA", "Keyed/Settings.xml", "Keyed/Settings__ModA.xml") in originals

    again = audit_pack(str(pack), LANG)
    assert again["same_rel_path_collision_count"] == 0
    assert again["collision_map_issues"] == []
    assert resolve_filename_collisions(str(pack), LANG, apply=True)["rename_count"] == 0


def test_collision_lookup_maps_sync_target(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    resolve_filename_collisions(str(pack), LANG, apply=True)
    lookup = load_collision_lookup(pack)

    dst = pack / "1.6" / "ModB" / "Languages" / LANG / "Keyed" / "Settings.xml"
    mapped = map_collision_target(dst, pack, lookup)
    assert mapped == pack / "1.6" / "ModB" / "Languages" / LANG / "Keyed" / "Settings__ModB.xml"

    other = pack / "1.6" / "ModB" / "Languages" / LANG / "Keyed" / "Other.xml"
    assert map_collision_target(other, pack, lookup) == other


def test_redirect_to_loaded_restores_version_segment(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    index = build_loaded_index(parse_load_folders(pack))

    stripped = pack / "1.6" / "ModA" / "Sub" / "Languages" / LANG / "Keyed" / "Sub.xml"
    assert redirect_to_loaded(stripped, pack, index) == (
        pack / "1.6" / "ModA" / "1.6" / "Sub" / "Languages" / LANG / "Keyed" / "Sub.xml"
    )
    loaded = pack / "1.6" / "ModB" / "Languages" / LANG / "Keyed" / "Settings.xml"
    assert redirect_to_loaded(loaded, pack, index) == loaded


def test_merge_lang_tree_keeps_target_chinese_and_deletes_source(tmp_path):
    pack = _make_pack(tmp_path / "pack")
    _write(pack, f"1.6/ModA/Sub/Languages/{LANG}/DefInjected/ThingDef/Things.xml", {"Chair.label": "椅子"})

    preview = merge_lang_tree(str(pack), "1.6/ModA/Sub", "1.6/ModA/1.6/Sub", LANG, apply=False)
    assert preview["copy_files"] == ["DefInjected/ThingDef/Things.xml"]
    assert preview["merge_files"] == [{"file": "Keyed/Sub.xml", "added_keys": 1, "filled_keys": 0}]
    assert preview["conflict_count"] == 1
    assert (pack / "1.6/ModA/Sub").is_dir()

    done = merge_lang_tree(str(pack), "1.6/ModA/Sub", "1.6/ModA/1.6/Sub", LANG, apply=True)
    assert done["ok"] is True
    target = pack / f"1.6/ModA/1.6/Sub/Languages/{LANG}"
    text = (target / "Keyed" / "Sub.xml").read_text(encoding="utf-8")
    assert "旧子项" in text and "新增子项" in text and "新子项<" not in text
    assert (target / "DefInjected" / "ThingDef" / "Things.xml").is_file()
    assert not (pack / "1.6/ModA/Sub").exists()
    assert (pack / "1.6/ModA").is_dir()


def test_sync_uses_load_folders_and_collision_map(tmp_path):
    from extract.sync_to_zh_pack import run_sync

    pack = _make_pack(tmp_path / "pack")
    resolve_filename_collisions(str(pack), LANG, apply=True)

    extract = tmp_path / "extract"
    _write(extract, f"b.pkg/Languages/{LANG}/Keyed/Settings.xml", {"K2": "Quirk", "K4": "New key"})
    _write(extract, f"a.pkg/1.6/Sub/Languages/{LANG}/Keyed/Sub.xml", {"S1": "Sub one", "S3": "Sub three"})

    result = run_sync(extract, pack)

    by_pkg = {m["packageId"]: m for m in result["mods"]}
    assert by_pkg["b.pkg"]["zh_folder"] == "1.6/ModB"
    assert by_pkg["b.pkg"]["folder_source"] == "load_folders"
    assert by_pkg["a.pkg"]["zh_folder"] == "1.7/ModA"

    renamed = pack / f"1.6/ModB/Languages/{LANG}/Keyed/Settings__ModB.xml"
    text = renamed.read_text(encoding="utf-8")
    assert "特质" in text and "K4" in text
    assert not (pack / f"1.6/ModB/Languages/{LANG}/Keyed/Settings.xml").exists()

    loaded_sub = pack / f"1.7/ModA/1.6/Sub/Languages/{LANG}/Keyed/Sub.xml"
    assert loaded_sub.is_file()
    assert not (pack / "1.7/ModA/Sub").exists()


def test_finish_pack_sync_backs_up_syncs_and_renames(tmp_path):
    from extract.pack_pipeline import finish_pack_sync

    pack = _make_pack(tmp_path / "pack")
    _write(pack, ".git/objects/x.xml", {"G": "git"})
    extract = tmp_path / "extract"
    _write(extract, f"b.pkg/Languages/{LANG}/Keyed/Settings.xml", {"K4": "New key"})
    _write(extract, f"zz.unknown/Languages/{LANG}/Keyed/Z.xml", {"Z": "Zed"})

    preview = finish_pack_sync(extract, pack, language=LANG, backup_base=tmp_path / "bk")
    assert preview["renames"]["mode"] == "dry-run" and preview["renames"]["rename_count"] == 2
    assert preview["sync"]["unmapped"] == ["zz.unknown"]
    backup = Path(preview["sync"]["backup_dir"])
    assert (backup / "LoadFolders.xml").is_file() and not (backup / ".git").exists()

    done = finish_pack_sync(extract, pack, language=LANG, apply_renames=True, backup=False)
    assert done["renames"]["rename_count"] == 2
    assert done["audit_summary"]["same_rel_path_collisions"] == 0
    assert "K4" in (pack / f"1.6/ModB/Languages/{LANG}/Keyed/Settings__ModB.xml").read_text(encoding="utf-8")


def test_modlist_filter_skips_excluded_packages():
    from extract.batch_extract_modlist import DEFAULT_RJW_FILTER, filter_package_ids

    kept = filter_package_ids(["rim.job.world", "rim.job.world.pe", "rjw.quirks", "other.mod"], DEFAULT_RJW_FILTER)
    assert kept == ["rim.job.world", "rjw.quirks"]


def test_scan_and_check_skip_git_dirs(tmp_path):
    from batch.checks import check_chinese_translations
    from batch.untranslated import scan_untranslated

    pack = _make_pack(tmp_path / "pack")
    _write(pack, f".git-rewrite/t/1.6/ModA/Languages/{LANG}/Keyed/Old.xml", {"Old": "Untranslated text"})
    _write(pack, f"1.6/ModB/Languages/{LANG}/Keyed/Extra.xml", {"E1": "Untranslated text"})

    scan_untranslated(str(pack), str(tmp_path / "work"), language=LANG, with_hints=False)
    items = json.loads((tmp_path / "work" / "all.json").read_text(encoding="utf-8"))
    assert [it["tag"] for it in items] == ["E1"]

    report = check_chinese_translations(str(pack), language=LANG, recursive=True)
    assert report["lang_dirs_checked"] == 5


def test_cli_pack_audit_and_resolve_json(tmp_path):
    pack = _make_pack(tmp_path / "pack")

    def run(*args):
        proc = subprocess.run(
            [sys.executable, "cli.py", *args, "--json"],
            cwd=str(PROJECT_ROOT), capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        return proc.returncode, json.loads(proc.stdout)

    code, payload = run("pack-audit", "--root", str(pack), "--language", LANG)
    assert code == 1 and payload["command"] == "pack-audit"
    assert payload["same_rel_path_collision_count"] == 1

    code, payload = run("resolve-filename-collisions", "--root", str(pack), "--language", LANG)
    assert code == 0 and payload["mode"] == "dry-run" and payload["rename_count"] == 2

    code, payload = run("pack-audit", "--root", str(tmp_path), "--language", LANG)
    assert code == 1 and payload["ok"] is False
