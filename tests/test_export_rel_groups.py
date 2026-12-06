"""测试 LoadFolders 导出路径不再被压扁合并"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from extract.workflow.manager import get_content_roots_from_load_folders
from utils.constants import LOAD_FOLDERS_FILENAME


def _write_load_folders(mod_dir: Path, body: str) -> None:
    (mod_dir / LOAD_FOLDERS_FILENAME).write_text(
        f'<?xml version="1.0" encoding="utf-8"?>\n<loadFolders>\n{body}\n</loadFolders>\n',
        encoding="utf-8",
    )


def _export_rels(mod_dir: Path, version: str = "1.6"):
    entries = get_content_roots_from_load_folders(str(mod_dir), version)
    scan_base = mod_dir.resolve()
    rels = []
    for full_path, _attrs in entries:
        rel = str(Path(full_path).resolve().relative_to(scan_base)).replace("\\", "/")
        if rel in ("", ".", "/"):
            rel = ""
        rels.append(rel)
    return rels


def test_load_folders_paths_keep_separate_export_rels():
    """Base + v1.6 + Biotech 应各自保留相对路径，不能压成单一根 Languages。"""
    with tempfile.TemporaryDirectory() as d:
        mod = Path(d)
        for name in ("Base", "v1.6", "Biotech"):
            (mod / name).mkdir()
            (mod / name / "Defs").mkdir()
        _write_load_folders(
            mod,
            """  <v1.6>
    <li>Base</li>
    <li>v1.6</li>
    <li IfModActive="Ludeon.RimWorld.Biotech">Biotech</li>
  </v1.6>""",
        )
        rels = _export_rels(mod, "1.6")
        assert rels == ["Base", "v1.6", "Biotech"]


def test_root_and_version_dirs_keep_separate_export_rels():
    """/ 与 1.6 应分别导出，而不是合并。"""
    with tempfile.TemporaryDirectory() as d:
        mod = Path(d)
        (mod / "1.6").mkdir()
        (mod / "Defs").mkdir()
        (mod / "1.6" / "Defs").mkdir()
        _write_load_folders(
            mod,
            """  <v1.6>
    <li>/</li>
    <li>1.6</li>
  </v1.6>""",
        )
        rels = _export_rels(mod, "1.6")
        assert "" in rels
        assert "1.6" in rels
        assert len(rels) == 2
