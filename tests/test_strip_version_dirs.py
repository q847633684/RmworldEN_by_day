"""扁平导出：剥掉路径中的纯版本号段"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.path_utils import is_version_dir_name, strip_version_dir_segments


def test_strip_version_dir_segments():
    assert strip_version_dir_segments("") == ""
    assert strip_version_dir_segments("/") == ""
    assert strip_version_dir_segments("1.6") == ""
    assert strip_version_dir_segments("1.7") == ""
    assert strip_version_dir_segments("1.6/Mods/Royalty") == "Mods/Royalty"
    assert strip_version_dir_segments("1.7/Mods/Anomaly") == "Mods/Anomaly"
    assert strip_version_dir_segments("Mods/Royalty") == "Mods/Royalty"
    assert strip_version_dir_segments("1.6NotOdyssey") == "1.6NotOdyssey"
    assert strip_version_dir_segments("1.6/LoadFolders/X") == "LoadFolders/X"


def test_is_version_dir_name():
    assert is_version_dir_name("1.6")
    assert is_version_dir_name("1.7")
    assert not is_version_dir_name("1.6NotOdyssey")
    assert not is_version_dir_name("Mods")
    assert not is_version_dir_name("Languages")
