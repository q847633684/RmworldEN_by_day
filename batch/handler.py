"""
批量处理处理器
批量导入（批量提取已迁至 extract.batch_extract，批量完整流程已迁至 full_pipeline）
"""

import csv
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

from utils.constants import CSV_TRANSLATION_HEADER, TOTAL_CSV_NAME
from utils.csv_utils import open_csv_reader
from utils.interaction import safe_input
from utils.ui_style import ui

from extract.batch_extract import handle_batch_vanilla_extract
from import_template.importers import import_translations


def batch_import_from_csv(
    output_base_path: Path,
    csv_path: str,
    language: Optional[str] = None,
) -> Tuple[int, int, List[str]]:
    """
    从总 CSV 按 mod 列分片导入到各模组目录。
    Returns: (success_count, total_count, failed_list)
    """
    try:
        with open_csv_reader(csv_path) as f:
            reader = csv.DictReader(f)
            fieldnames_list = reader.fieldnames or []
            if "mod" not in fieldnames_list:
                return 0, 0, []
            all_fieldnames = list(fieldnames_list)
            rows_by_mod = {}
            for row in reader:
                mod_name = (row.get("mod") or "").strip()
                if mod_name:
                    rows_by_mod.setdefault(mod_name, []).append(row)
    except (OSError, IOError, csv.Error):
        raise

    fieldnames = [c for c in all_fieldnames if c != "mod"] or list(CSV_TRANSLATION_HEADER)
    success = 0
    failed: List[str] = []
    for mod_folder, mod_rows in rows_by_mod.items():
        mod_dir = str(output_base_path / mod_folder)
        if not (output_base_path / mod_folder).is_dir():
            failed.append(f"{mod_folder}（目录不存在）")
            continue
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                suffix=".csv",
                delete=False,
                encoding="utf-8",
                newline="",
            ) as tmp:
                w = csv.DictWriter(tmp, fieldnames=fieldnames, extrasaction="ignore")
                w.writeheader()
                for row in mod_rows:
                    w.writerow({k: row.get(k, "") for k in fieldnames})
                tmp_path = tmp.name
            ok = import_translations(
                csv_path=tmp_path,
                mod_dir=mod_dir,
                merge=True,
                auto_create_templates=True,
                language=language,
            )
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except OSError:
                pass
            if ok:
                success += 1
            else:
                failed.append(mod_folder)
        except Exception as e:  # pylint: disable=broad-except
            failed.append(f"{mod_folder}: {e}")
    return success, len(rows_by_mod), failed


def handle_batch_import_translations():
    """从总 CSV 批量导入翻译到各模组目录，按 mod 列分片，导入时使用 key+file 双校验。"""
    ui.print_section_header("批量导入翻译", ui.Icons.BATCH)
    out_raw = safe_input(ui.get_input_prompt("请输入批量导出根目录（即各模组所在父目录）"))
    if not out_raw or not out_raw.strip():
        ui.print_error("未输入根目录，已取消")
        return
    output_base = Path(out_raw.strip())
    if not output_base.is_dir():
        ui.print_error(f"目录不存在: {output_base}")
        return
    default_total = str(output_base / TOTAL_CSV_NAME)
    csv_raw = safe_input(
        ui.get_input_prompt("总 CSV 路径", default=default_total)
    )
    if csv_raw is None:
        return
    total_csv = (csv_raw or default_total).strip()
    if not Path(total_csv).is_file():
        ui.print_error(f"文件不存在: {total_csv}")
        return
    try:
        success, total, failed = batch_import_from_csv(output_base, total_csv, language=None)
    except (OSError, IOError, csv.Error) as e:
        ui.print_error(f"读取总 CSV 失败: {e}")
        return
    if total == 0:
        ui.print_warning("总 CSV 中无有效 mod 列或数据，已取消")
        return
    ui.print_success(f"批量导入完成：成功 {success}，失败 {len(failed)}")
    if failed:
        for x in failed:
            ui.print_warning(f"  · {x}")


def handle_batch():
    """处理批量操作功能"""
    ui.print_section_header("批量处理", ui.Icons.BATCH)
    ui.print_menu_item("1", "批量提取（Vanilla 前缀模组）", "从 Workshop 扫描并导出到 指定目录/模组名/", ui.Icons.SCAN, compact=True)
    ui.print_menu_item("2", "批量导入翻译", "从总 CSV 按 mod 分片导入，key+路径双校验", ui.Icons.FOLDER, compact=True)
    ui.print_menu_item("q", "返回主菜单", "", ui.Icons.BACK, compact=True)

    choice = safe_input(ui.get_input_prompt("请选择", options="1 / 2 / q"))
    if choice is None:
        return
    choice = (choice or "").strip().lower()
    if choice == "q":
        return
    if choice == "1":
        handle_batch_vanilla_extract()
        return
    if choice == "2":
        handle_batch_import_translations()
        return
    ui.print_warning("无效选项，请选择 1、2 或 q")
