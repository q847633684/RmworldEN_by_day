"""DefInjected 复数目录名应归一为 Class 名。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from extract.workflow.rel_path_converter import (
    add_def_type_prefix_to_definjected,
    normalize_definjected_type_folder,
)


def test_normalize_plural_folders():
    assert normalize_definjected_type_folder("ThingDefs") == "ThingDef"
    assert normalize_definjected_type_folder("HediffDefs") == "HediffDef"
    assert normalize_definjected_type_folder("InteractionDefs") == "InteractionDef"
    assert normalize_definjected_type_folder("TipSetDefs") == "TipSetDef"
    assert normalize_definjected_type_folder("ThingDef") == "ThingDef"
    assert normalize_definjected_type_folder("rjw.HediffDef_SexPart") == (
        "rjw.HediffDef_SexPart"
    )


def test_add_prefix_rewrites_plural_rel():
    items = [
        (
            "Bed.label",
            "床",
            "label",
            "ThingDefs/Items_WhoreBeds.xml",
            "bed",
        )
    ]
    out = add_def_type_prefix_to_definjected(items)
    assert out[0][0] == "ThingDef/Bed.label"
    assert out[0][3] == "ThingDef/Items_WhoreBeds.xml"
