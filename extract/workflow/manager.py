"""
模板管理器

负责翻译模板的完整生命周期管理，协调各个组件完成复杂的翻译提取和生成流程
"""

import csv
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from user_config import UserConfigManager
from utils.constants import (
    CSV_TRANSLATION_HEADER,
    DEFS_DIR,
    DEFINJECTED_DIR,
    KEYED_DIR,
    LOAD_FOLDERS_FILENAME,
    PATH_HISTORY_IMPORT_CSV,
)
from utils.csv_utils import open_csv_writer
from utils.lang_path_collision import (
    normalize_definjected_rel,
    normalize_keyed_rel,
)
from utils.logging_config import (get_logger, log_data_processing,
                                  log_user_action)
from utils.ui_style import ui
from utils.utils import sanitize_xml

from ..core.exporters import DefInjectedExporter, KeyedExporter
from ..core.extractors import DefInjectedExtractor, DefsScanner, KeyedExtractor
from ..utils import SmartMerger
from ..utils.merger import dedupe_translations_by_key

from .rel_path_converter import (
    add_def_type_prefix_to_definjected,
    apply_if_defs_by_type,
    normalize_input_rel_path_for_merge,
    strip_def_type_for_definjected_export,
)


def _resolve_en_language(language: Optional[str] = None) -> str:
    if language:
        return language
    try:
        return UserConfigManager.get_instance().language_config.get_value(
            "en_language", "English"
        )
    except Exception:
        return "English"


def _lang_subdir_has_xml(content_root: Path, language: str, subdir: str) -> bool:
    """Languages/<language>/<subdir> 下是否有 xml（语言名不区分大小写）。"""
    languages = content_root / "Languages"
    if not languages.is_dir():
        return False
    lang_lower = language.lower()
    for lang_dir in languages.iterdir():
        if not lang_dir.is_dir() or lang_dir.name.lower() != lang_lower:
            continue
        target = lang_dir / subdir
        if target.is_dir() and any(target.rglob("*.xml")):
            return True
    return False


def inspect_content_root_sources(
    content_root: str, language: Optional[str] = None
) -> Dict[str, bool]:
    """
    检查内容根是否具备可提取源：
    - defs: 直接子目录 Defs
    - keyed / definjected: Languages/<en>/Keyed 或 DefInjected 含 xml
    """
    root = Path(content_root)
    en = _resolve_en_language(language)
    config = UserConfigManager.get_instance()
    keyed_name = config.language_config.get_value("keyed_dir", "Keyed")
    di_name = config.language_config.get_value("definjected_dir", "DefInjected")
    return {
        "defs": (root / DEFS_DIR).is_dir(),
        "keyed": _lang_subdir_has_xml(root, en, keyed_name),
        "definjected": _lang_subdir_has_xml(root, en, di_name),
    }


def content_root_has_extractable_source(
    content_root: str, language: Optional[str] = None
) -> bool:
    """内容根是否有 Defs 或英文 Keyed/DefInjected（可提取）。"""
    kinds = inspect_content_root_sources(content_root, language)
    return bool(kinds["defs"] or kinds["keyed"] or kinds["definjected"])


def find_content_roots(
    base_path: str, language: Optional[str] = None
) -> List[str]:
    """
    发现所有「内容根目录」：含 Defs 的目录 + 含 Languages/<lang>/Keyed 或 DefInjected 的目录。
    统一逻辑：从某目录提取的 Defs/Keyed 都放在该目录下的 Languages，每个内容根自包含。

    Args:
        base_path: 模组根或版本目录（如 workshop/3232074807 或 3232074807/1.6）
        language: 用于检测 Languages 的语言名（如 English），未传则用配置的 en_language

    Returns:
        去重且排序的路径列表，每个路径为「内容根」（该目录下 Defs 或 Languages 将参与提取/输出）
    """
    base = Path(base_path)
    if not base.is_dir():
        return []
    roots = set()
    # 1) 含 Defs 的目录
    for p in base.rglob(DEFS_DIR):
        if p.is_dir():
            roots.add(p.parent)
    # 2) 含 Languages/<lang>/Keyed 或 DefInjected 的目录（Keyed 与 Defs 同逻辑：在哪就在同目录下 Languages）
    config = UserConfigManager.get_instance()
    language = _resolve_en_language(language)
    keyed_dir_name = config.language_config.get_value("keyed_dir", "Keyed")
    definjected_dir_name = config.language_config.get_value(
        "definjected_dir", "DefInjected"
    )
    lang_lower = language.lower()
    for subdir_name in (keyed_dir_name, definjected_dir_name):
        for p in base.rglob(subdir_name):
            if not p.is_dir():
                continue
            try:
                # 期望结构: .../Languages/<lang>/Keyed（语言名不区分大小写）
                if p.parent.name.lower() != lang_lower:
                    continue
                grandparent_name = p.parent.parent.name
                # 标准：.../Languages/English/Keyed -> 内容根 = Languages 的上级（不会出现 root/语言/Keyed 无 Languages 层）
                if grandparent_name.lower() == "languages":
                    roots.add(p.parent.parent.parent)
            except (IndexError, AttributeError):
                continue
    return sorted(str(r) for r in roots)


def _parse_load_folders_from_mod(
    mod_dir: str, version: str = "1.6"
) -> Tuple[Dict[str, Dict[str, str]], List[str]]:
    """
    从原 mod 的 LoadFolders.xml 解析指定版本块：路径→属性，以及原始顺序的路径列表。
    只包含原文件中出现的路径，未在原 LoadFolders 中的目录（如 Source、RimJobWorld/Source）不应写入生成文件。

    Args:
        mod_dir: 模组根目录（其下应有 LoadFolders.xml）
        version: 版本块名，如 "1.6" -> 解析 <v1.6> 内的 <li>

    Returns:
        (path_to_attrib, ordered_paths)
        - path_to_attrib: 路径(归一化) -> { "IfModActive"/"IfModNotActive": "..." }，仅包含有属性的项
        - ordered_paths: 原文件中该版本块内 <li> 的路径顺序（归一化后），用于生成时只输出原 mod 里有的项
    """
    xml_path = Path(mod_dir) / LOAD_FOLDERS_FILENAME
    path_to_attrib: Dict[str, Dict[str, str]] = {}
    ordered_paths: List[str] = []
    if not xml_path.is_file():
        return path_to_attrib, ordered_paths
    version_tag = f"v{version}" if not version.startswith("v") else version
    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
        version_elem = root.find(version_tag)
        if version_elem is None:
            return path_to_attrib, ordered_paths
        for li in version_elem.findall("li"):
            path = (li.text or "").strip()
            if not path:
                continue
            key = path.replace("\\", "/")
            ordered_paths.append(key)
            attrib = {
                k: v
                for k, v in li.attrib.items()
                if k in ("IfModActive", "IfModNotActive")
            }
            if attrib:
                path_to_attrib[key] = attrib
    except (ET.ParseError, OSError, IOError):
        pass
    return path_to_attrib, ordered_paths


def _path_is_strict_under(path: str, ancestor: str) -> bool:
    """path 是否严格位于 ancestor 之下（ancestor 为 path 的祖先且 path != ancestor）。"""
    if path == ancestor:
        return False
    try:
        Path(path).resolve().relative_to(Path(ancestor).resolve())
        return True
    except ValueError:
        return False


def get_content_roots_from_load_folders(
    scan_base: str, version: str
) -> List[Tuple[str, Dict[str, str]]]:
    """
    从 LoadFolders.xml 的指定版本块（如 v1.6）读取要加载的路径及每条目的属性。

    - 有 <li>/</li> 就扫模组根，无则不扫；有 <li>1.6</li> 就扫 1.6 目录，无则不扫。路径即 scan_base + li 文本。
    - 无 IfModActive/IfModNotActive 的路径已在 handler 里合并成一个 Languages。

    Args:
        scan_base: 模组根目录（其下应有 LoadFolders.xml）
        version: 版本名，如 "1.6" -> 解析 <v1.6> 内的 <li>

    Returns:
        [(绝对路径, 属性字典), ...]。同一物理目录只出现一次（按首次出现的属性），避免重复扫描。
    """
    path_to_attrib, ordered_paths = _parse_load_folders_from_mod(scan_base, version)
    base = Path(scan_base)
    result: List[Tuple[str, Dict[str, str]]] = []
    seen_resolved: set = set()
    for p in ordered_paths:
        p_norm = (p or "").strip().replace("\\", "/")
        if p_norm in ("", "/", "."):
            full = base
        else:
            full = base / p_norm.replace("/", os.sep)
        if not full.exists() or not full.is_dir():
            continue
        resolved = str(full.resolve())
        if resolved in seen_resolved:
            continue
        seen_resolved.add(resolved)
        attrs = path_to_attrib.get(p_norm, {})
        result.append((resolved, attrs))
    # 排除某路径下的 Languages 子目录作为内容根
    result = [
        (r, a) for r, a in result
        if not any(
            _path_is_strict_under(r, s) and Path(r).name.lower() == "languages"
            for s, _ in result
            if s != r
        )
    ]
    return result


def generate_load_folders_xml(
    output_dir: str,
    folder_names: List[str],
    version: str = "1.6",
    mod_dir: Optional[str] = None,
) -> Optional[Path]:
    """
    在输出目录生成 LoadFolders.xml，供外部导出时让 RimWorld 正确加载子目录。
    若提供 mod_dir：从原 mod 的 LoadFolders.xml 读取路径顺序与 IfModActive/IfModNotActive，
    只生成原文件中出现的路径（不生成 Source、RimJobWorld/Source 等原 mod 未列出的目录）。

    Args:
        output_dir: 输出根目录（xml 将写在此目录下）
        folder_names: 本次导出的目录名（相对路径）；当提供 mod_dir 时仅输出其中在原 LoadFolders 里存在的项
        version: 版本标签，如 "1.6" -> <v1.6>
        mod_dir: 原模组根目录，用于读取 LoadFolders.xml 的路径列表与属性（可选）

    Returns:
        生成的 LoadFolders.xml 路径，失败返回 None
    """
    if not folder_names:
        return None
    folder_set = {n.replace("\\", "/") for n in folder_names}
    li_attrs: Dict[str, Dict[str, str]] = {}
    ordered_paths: List[str] = []
    if mod_dir:
        li_attrs, ordered_paths = _parse_load_folders_from_mod(mod_dir, version)
        # 只保留「原 LoadFolders 中有」且「本次有导出」的路径，按原顺序
        to_output = [p for p in ordered_paths if p in folder_set]
        # 若版本结构下原文件只列了版本块（如仅 "1.6"）导致交集为空，则用本次导出的目录列表生成，避免不生成文件
        if not to_output and folder_set:
            to_output = sorted(folder_set)
    else:
        to_output = list(folder_set)
    if not to_output:
        return None
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    version_tag = f"v{version}" if not version.startswith("v") else version
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        "<loadFolders>",
        f"  <{version_tag}>",
    ]
    for name in to_output:
        attrs = li_attrs.get(name, {})
        if attrs:
            attr_str = " ".join(f'{k}="{v}"' for k, v in sorted(attrs.items()))
            lines.append(f"    <li {attr_str}>{name}</li>")
        else:
            lines.append(f"    <li>{name}</li>")
    lines.append(f"  </{version_tag}>")
    lines.append("</loadFolders>")
    xml_path = out / LOAD_FOLDERS_FILENAME
    try:
        xml_path.write_text("\n".join(lines), encoding="utf-8")
        return xml_path
    except (OSError, IOError):
        return None


def generate_total_load_folders_xml(
    output_dir: str,
    version: str,
    entries: List[Tuple[str, Dict[str, str], Optional[str]]],
) -> Optional[Path]:
    """
    生成批量导出用的总 LoadFolders.xml：每个条目为 (路径, 属性字典, 可选注释)。
    路径为相对输出根的路径（如 "Vanilla Brewing Expanded/1.6"）；无 IfModActive 时由调用方
    传入 packageId 等属性；comment 为 None 或 "<!-- Mod Name -->" 在该 <li> 前输出。
    """
    if not entries:
        return None
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    version_tag = f"v{version}" if not version.startswith("v") else version
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        "<loadFolders>",
        f"  <{version_tag}>",
    ]
    for path, attrs, comment_before in entries:
        if comment_before:
            lines.append(f"    {comment_before}")
        path_norm = (path or "").replace("\\", "/")
        if attrs:
            attr_str = " ".join(f'{k}="{v}"' for k, v in sorted(attrs.items()))
            lines.append(f"    <li {attr_str}>{path_norm}</li>")
        else:
            lines.append(f"    <li>{path_norm}</li>")
    lines.append(f"  </{version_tag}>")
    lines.append("</loadFolders>")
    xml_path = out / LOAD_FOLDERS_FILENAME
    try:
        xml_path.write_text("\n".join(lines), encoding="utf-8")
        return xml_path
    except (OSError, IOError):
        return None


def _language_data_has_keys(root) -> bool:
    """LanguageData 下是否还有真正的翻译元素（注释不算）。"""
    for child in root:
        if isinstance(getattr(child, "tag", None), str):
            return True
    return False


def _remove_empty_parents(start_dir: Path, stop_at: Path) -> None:
    """自下而上删除空目录，不删除 stop_at 本身。"""
    try:
        stop_at = stop_at.resolve()
        current = start_dir.resolve()
    except OSError:
        return
    while current != stop_at and stop_at in current.parents:
        try:
            if any(current.iterdir()):
                break
            parent = current.parent
            current.rmdir()
            current = parent
        except OSError:
            break


class TemplateManager:
    """
    翻译模板管理器

    负责翻译模板的完整生命周期管理，协调各个组件完成复杂的翻译提取和生成流程
    """

    def __init__(self):
        """初始化模板管理器"""
        self.logger = get_logger(f"{__name__}.TemplateManager")
        self.logger.debug("初始化TemplateManager")

        # 初始化组件
        self.config = UserConfigManager.get_instance()
        self.definjected_extractor = DefInjectedExtractor(self.config)
        self.keyed_extractor = KeyedExtractor(self.config)
        self.defs_scanner = DefsScanner(self.config)
        self.definjected_exporter = DefInjectedExporter(self.config)
        self.keyed_exporter = KeyedExporter(self.config)

    def extract_and_generate_templates(
        self,
        import_dir: str,
        import_language: str,
        output_dir: str,
        output_language: str,
        data_source_choice: Optional[str] = None,
        template_structure: Optional[str] = None,
        has_input_keyed: bool = True,
        output_csv: Optional[str] = None,
        scan_label: Optional[str] = None,
    ) -> tuple[List[Tuple[str, str, str, str]], str]:
        """
        提取翻译数据并生成模板，同时导出CSV。
        Keyed/DefInjected 与 Defs 同逻辑：从当前内容根 import_dir 读取，输出到 output_dir。

        Args:
            import_dir: 当前内容根路径
            import_language: 输入语言代码
            output_dir: 输出目录路径
            output_language: 输出语言代码
            data_source_choice: 数据来源选择 ('definjected_only' 或 'defs_only')
            template_structure: 模板结构选择
            has_input_keyed: 是否包含Keyed输入
            output_csv: CSV输出文件名
            scan_label: 若指定则按「扫描\"label\"下」+  keyed/Defs 进度与获取数输出；生成阶段用「生成」+ Keyed/DefInjected 进度与条数

        Returns:
            tuple[List[Tuple[str, str, str, str]], str]: (提取的翻译数据, CSV文件路径)
        """
        self.logger.debug(
            "开始提取翻译数据并生成模板: import_dir=%s, output_dir=%s",
            import_dir,
            output_dir,
        )
        log_user_action(
            "提取翻译模板",
            import_dir=import_dir,
            output_dir=output_dir,
            data_source=data_source_choice,
            template_structure=template_structure,
        )

        # 步骤1：提取翻译数据（Keyed/DefInjected 与 Defs 同逻辑：从当前内容根 import_dir 读取）
        keyed_translations, def_translations = self.extract_all_translations(
            import_dir,
            import_language,
            data_source_choice=data_source_choice,
            has_input_keyed=has_input_keyed,
            scan_label=scan_label,
        )

        if not keyed_translations and not def_translations:
            self.logger.warning("未找到任何翻译数据")
            ui.print_warning("无数据")
            return [], ""

        def_translations = apply_if_defs_by_type(
            def_translations, template_structure
        )
        # 来自 Defs 的 key 含 def_type，写出 DefInjected/CSV 前需去除
        def_translations = strip_def_type_for_definjected_export(def_translations)

        # 步骤2：根据用户选择的输出模式生成翻译模板
        self._generate_templates_to_output_dir_with_structure(
            output_dir=output_dir,
            output_language=output_language,
            keyed_translations=keyed_translations,
            def_translations=def_translations,
            template_structure=template_structure,
            has_input_keyed=has_input_keyed,
            use_compact_format=scan_label is not None,
        )

        # 步骤3：导出CSV到输出目录
        csv_path = self._save_translations_to_csv(
            keyed_translations,
            def_translations,
            output_dir,
            output_language,
            output_csv,
        )
        all_translations = keyed_translations + def_translations
        # 记录数据处理统计
        log_data_processing(
            "提取翻译模板",
            len(all_translations),
            data_source=data_source_choice,
            template_structure=template_structure,
        )

        self.logger.debug("模板生成完成，总计 %s 条翻译", len(all_translations))
        return all_translations, csv_path

    def extract_and_generate_templates_from_roots(
        self,
        import_dirs: List[str],
        import_language: str,
        output_dir: str,
        output_language: str,
        data_source_choice: Optional[str] = None,
        template_structure: Optional[str] = None,
        has_input_keyed: bool = True,
        output_csv: Optional[str] = None,
        scan_labels: Optional[List[str]] = None,
    ) -> tuple[List[Tuple[str, str, str, str]], str]:
        """
        从多个内容根提取并合并到同一输出目录（一个 Languages/Keyed、一个 Languages/DefInjected）。
        用于「无 LoadFolders」或 LoadFolders 中版本路径（如 1.6）时，版本目录+同级目录合并导出。
        scan_labels: 与 import_dirs 一一对应的显示标签（如 "/", "1.6"），用于输出「扫描"xxx"下」。
        """
        all_keyed: List[Tuple] = []
        all_def: List[Tuple] = []
        for i, import_dir in enumerate(import_dirs):
            scan_label = (
                scan_labels[i] if scan_labels and i < len(scan_labels) else None
            )
            k, d = self.extract_all_translations(
                import_dir,
                import_language,
                data_source_choice=data_source_choice,
                has_input_keyed=has_input_keyed,
                scan_label=scan_label,
            )
            all_keyed.extend(k)
            all_def.extend(d)
        if len(import_dirs) > 1:
            all_keyed, all_def = dedupe_translations_by_key(all_keyed, all_def)
        if not all_keyed and not all_def:
            self.logger.warning("多根合并：未找到任何翻译数据")
            ui.print_warning("无数据")
            return [], ""
        log_user_action(
            "提取翻译模板（多根合并）",
            import_dirs=import_dirs,
            output_dir=output_dir,
            data_source=data_source_choice,
            template_structure=template_structure,
        )
        ts = template_structure or "original_structure"
        all_def = apply_if_defs_by_type(all_def, ts)
        all_def = strip_def_type_for_definjected_export(all_def)
        self._generate_templates_to_output_dir_with_structure(
            output_dir=output_dir,
            output_language=output_language,
            keyed_translations=all_keyed,
            def_translations=all_def,
            template_structure=ts,
            has_input_keyed=has_input_keyed,
        )
        csv_path = self._save_translations_to_csv(
            all_keyed,
            all_def,
            output_dir,
            output_language,
            output_csv,
        )
        all_translations = all_keyed + all_def
        log_data_processing(
            "提取翻译模板（多根合并）",
            len(all_translations),
            data_source=data_source_choice,
            template_structure=template_structure,
        )
        return all_translations, csv_path

    def merge_mode(
        self,
        import_dir: str,
        import_language: str,
        output_dir: str,
        output_language: str,
        data_source_choice: str = "defs_only",
        has_input_keyed: bool = True,
        output_csv: Optional[str] = None,
        input_keyed: Optional[List[Tuple]] = None,
        input_def: Optional[List[Tuple]] = None,
        import_label: Optional[str] = None,
        template_structure: Optional[str] = None,
    ) -> tuple[List[Tuple[str, str, str, str]], str]:
        """
        执行智能合并模式处理翻译数据。
        若提供 input_keyed/input_def（多根合并后的数据），则不再从 import_dir 提取。

        Args:
            input_keyed: 可选，预提取的 Keyed 数据（多根合并时传入）
            input_def: 可选，预提取的 DefInjected 数据（多根合并时传入）
            import_label: 可选，当前组显示标签（如 "/", "1.6"），用于「【输入】xxx 英文源」「【输出】xxx 现有翻译」及扫描输出
        """
        if input_keyed is not None and input_def is not None:
            pass
        else:
            if import_label:
                ui.print_info(f"【输入】{import_label} 英文源")
            else:
                ui.print_info("【输入】英文源")
            input_keyed, input_def = self.extract_all_translations(
                import_dir,
                import_language,
                data_source_choice=data_source_choice,
                has_input_keyed=has_input_keyed,
                scan_label=import_label,
            )

        # 输入为空时跳过输出扫描与合并，减少无意义扫描
        if not input_keyed and not input_def:
            if import_label:
                ui.print_info(f"  [{import_label}] 无输入，跳过")
            else:
                ui.print_info("  无输入，跳过")
            return [], ""

        input_def = apply_if_defs_by_type(
            input_def, template_structure or "original_structure"
        )
        # 批量合并：先转换输入 rel_path=def_type/文件名.xml，再按 (key, rel_path) 匹配
        input_def = normalize_input_rel_path_for_merge(input_def)

        # 步骤2：提取输出目录现有翻译
        if import_label:
            ui.print_info(f"【输出】{import_label} 现有翻译")
        else:
            ui.print_info("【输出】现有翻译")
        output_keyed, output_def = self.extract_all_translations(
            output_dir,
            output_language,
            data_source_choice="definjected_only",
            has_input_keyed=has_input_keyed,
            scan_label=import_label,
        )
        output_def = add_def_type_prefix_to_definjected(output_def)

        # 步骤3：智能合并（key 含 def_type，无需 scope）
        # 合并策略与元数据由调用方决定：保留现有翻译目录的 tag/rel_path，写回时路径正确
        # 某一侧输入为空时禁止合并该侧，否则会把已有译文全部标成「过时」并误删
        keyed_translations, keyed_stats = [], {}
        if input_keyed:
            keyed_translations, keyed_stats = SmartMerger.smart_merge_translations(
                input_data=input_keyed,
                output_data=output_keyed,
                include_unchanged=False,
                merge_strategy="output_priority",
                preserve_metadata=True,
            )
        elif output_keyed:
            ui.print_info("  本内容根无 Keyed 输入，跳过 Keyed 合并（保留已有）")

        def_translations, def_stats = [], {}
        if input_def:
            def_translations, def_stats = SmartMerger.smart_merge_translations(
                input_data=input_def,
                output_data=output_def,
                include_unchanged=False,
                merge_strategy="output_priority",
                preserve_metadata=True,
                strip_def_type_from_key=True,
                match_by_rel_path=True,
            )
        elif output_def:
            ui.print_info("  本内容根无 Defs/DefInjected 输入，跳过 DefInjected 合并（保留已有）")

        # 写入合并结果（仅更新、新增、过时等，不含「不变」）
        if keyed_translations:
            self._write_merged_translations(
                keyed_translations, output_dir, output_language, KEYED_DIR, keyed_stats
            )

        if def_translations:
            self._write_merged_translations(
                def_translations, output_dir, output_language, DEFINJECTED_DIR, def_stats
            )
        elif def_stats:
            total_def = def_stats.get("merged_count", 0) + def_stats.get(
                "unchanged_count", 0
            )
            if total_def or len(input_def) or len(output_def):
                u, n, c = (
                    def_stats.get("updated_count", 0),
                    def_stats.get("new_count", 0),
                    def_stats.get("unchanged_count", 0),
                )
                ui.print_success(
                    f"合并 DefInjected → {total_def} 条（更新 {u}，新增 {n}，不变 {c}）"
                )

        # 步骤4：导出CSV到输出目录（同上，仅含更新/新增/过时等，不含不变项）
        csv_path = self._save_translations_to_csv(
            keyed_translations,
            def_translations,
            output_dir,
            output_language,
            output_csv,
        )
        translations = keyed_translations + def_translations
        return translations, csv_path

    def extract_all_translations(
        self,
        import_dir: str,
        import_language: str,
        data_source_choice: Optional[str] = None,
        has_input_keyed: bool = True,
        scan_label: Optional[str] = None,
    ) -> List[Tuple[str, str, str, str, str]]:
        """
        提取所有翻译数据。
        Keyed/DefInjected 与 Defs 同逻辑：均从当前内容根 import_dir 读取（该目录下 Defs 或 Languages）。

        Args:
            import_dir: 当前内容根路径（Defs、Keyed、DefInjected 均在此目录下）
            import_language: 输入语言代码
            data_source_choice: 数据来源选择 ('definjected_only', 'defs_only')
            has_input_keyed: 是否包含Keyed输入
            scan_label: 若指定则按「扫描"label"下」分组合并输出，进度条用  keyed/Defs 前缀

        Returns:
            List[Tuple[str, str, str, str, str]]: 五元组列表 (key, text, tag, rel_path, en_text)
        """
        data_source_choice = data_source_choice or "defs_only"
        compact = scan_label is not None
        keyed_prefix = "  keyed" if compact else "扫描Keyed"
        defs_prefix = "  Defs" if compact else "扫描Defs"
        definjected_prefix = "  DefInjected" if compact else "扫描DefInjected"

        if compact:
            ui.print_info(f'扫描"{scan_label}"下')

        # 提取Keyed翻译（与 Defs 同逻辑：从当前内容根 import_dir 下的 Languages/.../Keyed 读取）
        if has_input_keyed:
            self.logger.debug("正在扫描 Keyed 目录...")
            keyed_translations = self.keyed_extractor.extract(
                import_dir, import_language, prefix=keyed_prefix
            )
            self.logger.debug(
                "从Keyed 目录提取到 %s 条 Keyed 翻译", len(keyed_translations)
            )
            if compact and keyed_translations:
                ui.print_info(f"     ；获取Keyed {len(keyed_translations)}")
        else:
            keyed_translations = []

        if data_source_choice == "definjected_only":
            self.logger.debug("正在扫描 DefInjected 目录...")
            definjected_translations = self.definjected_extractor.extract(
                import_dir, import_language, prefix=definjected_prefix
            )
            self.logger.info(
                "从DefInjected 目录提取到 %s 条 DefInjected 翻译",
                len(definjected_translations),
            )
            if compact:
                ui.print_info(f"     ；获取DefInjected {len(definjected_translations)} 条")
            else:
                parts = []
                if keyed_translations:
                    parts.append(f"Keyed {len(keyed_translations)}")
                parts.append(f"DefInjected {len(definjected_translations)} 条")
                ui.print_info("  " + ", ".join(parts))
            return (keyed_translations, definjected_translations)

        elif data_source_choice == "defs_only":
            self.logger.debug("正在扫描 Defs 目录...")
            defs_translations = self.defs_scanner.extract(
                import_dir, prefix=defs_prefix
            )
            self.logger.debug(
                "从Defs目录提取到 %s 条 Defs 翻译", len(defs_translations)
            )
            if compact:
                ui.print_info(f"     ；获取Defs {len(defs_translations)} 条")
            else:
                parts = []
                if keyed_translations:
                    parts.append(f"Keyed {len(keyed_translations)}")
                parts.append(f"Defs {len(defs_translations)} 条")
                ui.print_info("  " + ", ".join(parts))
            return (keyed_translations, defs_translations)

        # 如果到了这里，说明没有匹配的data_source_choice
        self.logger.warning("未知的data_source_choice: %s", data_source_choice)
        return []

    def _generate_templates_to_output_dir_with_structure(
        self,
        output_dir: str,
        output_language: str,
        keyed_translations: List[Tuple],
        def_translations: List[Tuple],
        template_structure: Optional[str],
        has_input_keyed: bool = True,
        use_compact_format: bool = False,
    ):
        """在指定输出目录生成翻译模板结构"""
        template_structure = template_structure or "original_structure"
        output_path = Path(output_dir)
        keyed_prefix = "  Keyed" if use_compact_format else None
        def_prefix = "  DefInjected" if use_compact_format else None

        if not keyed_translations and not def_translations:
            ui.print_warning("没有翻译数据需要生成模板")
            return

        if use_compact_format:
            ui.print_info("生成")

        # 生成Keyed模板
        if has_input_keyed and keyed_translations:
            self.keyed_exporter.export_keyed_template(
                output_dir, output_language, keyed_translations, prefix=keyed_prefix
            )
            self.logger.debug(
                "生成 %s 条 Keyed 模板到 %s", len(keyed_translations), output_path
            )
            if use_compact_format:
                ui.print_info(f"     ；生成Keyed {len(keyed_translations)} 条")
        elif has_input_keyed and not keyed_translations:
            ui.print_warning("未找到 Keyed 翻译数据，已跳过 Keyed 模板生成。")
        elif not has_input_keyed:
            ui.print_warning("未检测到输入 Keyed 目录，已跳过 Keyed 模板生成。")

        # 生成DefInjected模板
        if def_translations:
            self._generate_definjected_with_structure(
                def_translations,
                output_dir,
                output_language,
                template_structure,
                prefix=def_prefix,
            )
            if use_compact_format:
                ui.print_info(f"     ；生成DefInjected {len(def_translations)} 条")

    def _resolve_aggregated_definjected_after_write(self, output_dir: str) -> None:
        """
        提取写回后：同目录并存旧 DefType.xml 与新 basename 文件时，
        自动迁入中文并删除聚合文件（与 sync / 工具菜单同一逻辑）。
        """
        try:
            from extract.sync_to_zh_pack import resolve_aggregated_definjected_tree
        except ImportError:
            return
        st = resolve_aggregated_definjected_tree(Path(output_dir))
        if st.get("deleted_agg") or st.get("migrated_keys"):
            ui.print_info(
                f"已自动合并旧 DefType.xml：迁入 {st['migrated_keys']} 个 key，"
                f"删除 {st['deleted_agg']} 个聚合文件"
            )

    def _generate_definjected_with_structure(
        self,
        def_translations: List[Tuple],
        output_dir: str,
        output_language: str,
        template_structure: str,
        prefix: Optional[str] = None,
    ):
        """生成 DefInjected 模板，按 rel_path 分组导出（上游已根据 template_structure 处理好 rel_path）。"""
        self.definjected_exporter.export_translations(
            output_dir, output_language, def_translations, prefix=prefix
        )
        self.logger.debug("生成 %s 条 DefInjected 模板", len(def_translations))
        self._resolve_aggregated_definjected_after_write(output_dir)

    def _write_merged_translations(
        self,
        merged: List[Tuple],
        output_dir: str,
        output_language: str,
        sub_dir: str,
        merge_stats: Optional[dict] = None,
    ) -> None:
        """
        通用写回 XML 方法，支持 DefInjected 和 Keyed

        Args:
            merged: List[(key, test, tag, rel_path, en_test, history)]
            output_dir: 输出根目录
            sub_dir: 子目录名（defInjected 或 keyed）
            merge_stats: 合并统计（含 unchanged_count 等），用于正确显示「不变」数量（因 include_unchanged=False 时不变项不在 merged 中）
        """
        logger = get_logger(f"{__name__}.write_merged_translations")

        # 使用新配置系统获取语言目录
        config_manager = UserConfigManager.get_instance()
        base_dir = (
            config_manager.language_config.get_language_dir(output_dir, output_language)
            / sub_dir
        )

        # 按 rel_path 分组（规范化斜杠，避免同文件被拆成两次写入互相覆盖）
        file_groups = {}
        for item in merged:
            raw_rel = item[3] or ""
            if sub_dir == DEFINJECTED_DIR:
                rel_path = normalize_definjected_rel(raw_rel)
            elif sub_dir == KEYED_DIR:
                rel_path = normalize_keyed_rel(raw_rel)
            else:
                rel_path = raw_rel.replace("\\", "/")
            # 写回规范化路径，保证删除/迁入落在同一文件
            if rel_path != raw_rel:
                item = (item[0], item[1], item[2], rel_path) + tuple(item[4:])
            file_groups.setdefault(rel_path, []).append(item)

        # DefInjected：按 key map 合并后整文件写回 flat_with_li，避免列表 <li> 被拍扁/丢失
        if sub_dir == DEFINJECTED_DIR:
            from extract.utils.language_xml_io import (
                apply_updates_to_entries,
                parse_language_xml_entries,
                write_language_data,
            )

            for rel_path, items in file_groups.items():
                output_file = base_dir / rel_path
                output_file.parent.mkdir(parents=True, exist_ok=True)
                base_map = (
                    parse_language_xml_entries(output_file)
                    if output_file.exists()
                    else {}
                )
                merged_map = apply_updates_to_entries(base_map, items)
                if not merged_map:
                    if output_file.exists():
                        try:
                            output_file.unlink()
                            logger.info("已删除空翻译文件: %s", output_file)
                            _remove_empty_parents(output_file.parent, stop_at=base_dir)
                        except OSError as e:
                            logger.warning(
                                "删除空翻译文件失败: %s (%s)", output_file, e
                            )
                    else:
                        logger.info("跳过写入空翻译文件: %s", output_file)
                    continue
                write_language_data(output_file, merged_map)
                logger.info(
                    "成功保存文件: %s (%s 条翻译)", output_file, len(merged_map)
                )

            def _hist(item):
                return (item[5] or "") if len(item) > 5 else ""

            updated_count = sum(1 for item in merged if "更新于" in _hist(item))
            new_count = sum(1 for item in merged if "新增于" in _hist(item))
            migrated_count = (merge_stats or {}).get("migrated_count", 0)
            if migrated_count == 0:
                migrated_count = sum(
                    1 for item in merged if "已迁入原译文" in _hist(item)
                )
            outdated_count = (merge_stats or {}).get("outdated_count", 0)
            if outdated_count == 0:
                outdated_count = sum(
                    1
                    for item in merged
                    if "过时key，需删除" in _hist(item)
                    or "重复key，需删除" in _hist(item)
                )
            unchanged_count = (merge_stats or {}).get("unchanged_count", 0)
            if unchanged_count == 0:
                unchanged_count = sum(1 for item in merged if not _hist(item).strip())
            total_processed = len(merged) + unchanged_count
            ui.print_success(
                f"合并 {sub_dir} → {total_processed} 条"
                f"（更新 {updated_count}，新增 {new_count}，迁移 {migrated_count}，"
                f"删除 {outdated_count}，不变 {unchanged_count}）"
            )
            self._resolve_aggregated_definjected_after_write(output_dir)
            return

        processor = self.definjected_exporter.processor
        for rel_path, items in file_groups.items():
            output_file = base_dir / rel_path

            # 检查文件是否已存在
            if output_file.exists():
                # 读取现有XML文件
                existing_tree = processor.parse_xml(str(output_file))
                if existing_tree is not None:
                    root = existing_tree.getroot()
                    logger.info("更新现有文件: %s", output_file)
                else:
                    # 文件存在但解析失败，创建新的
                    logger.warning("无法解析现有文件，将重新创建: %s", output_file)
                    root = processor.create_element("LanguageData")
                    output_file.parent.mkdir(parents=True, exist_ok=True)
            else:
                # 文件不存在，创建新文件和目录
                logger.info("创建新文件: %s", output_file)
                output_file.parent.mkdir(parents=True, exist_ok=True)
                root = processor.create_element("LanguageData")

            # 更新或添加翻译条目
            for key, test, _, _, en_test, history in sorted(items, key=lambda x: x[0]):
                # 清理标签名：保留连字符（defName 可含连字符如 TM_Mecha-Golem_EarthCoreHD），其余非法字符替换为点
                clean_key = re.sub(r"[^A-Za-z0-9_.\-]", ".", key)
                if not re.match(r"^[A-Za-z_]", clean_key):
                    clean_key = "_" + clean_key

                hist_text = (history or "").strip()
                # 删除：重复 key、过时 key（含已迁入新路径的旧项 / 输出独有 key）
                should_delete = ("重复key，需删除" in hist_text) or (
                    "过时key，需删除" in hist_text
                ) or ("未识别字段，谨慎删除" in hist_text)

                # 查找现有元素
                existing_elem = root.find(clean_key)

                # 过时/重复：直接从旧文件删除（译文已迁到新路径时尤其需要）
                if should_delete:
                    if existing_elem is not None:
                        elem_index = list(root).index(existing_elem)
                        while elem_index > 0:
                            prev_child = root[elem_index - 1]
                            if type(prev_child).__name__ != "_Comment":
                                break
                            root.remove(prev_child)
                            elem_index -= 1
                        root.remove(existing_elem)
                        logger.info("已删除过时/重复 key: %s @ %s", clean_key, rel_path)
                    continue

                if existing_elem is not None:
                    # 更新现有元素
                    original_text = existing_elem.text or ""
                    elem_index = list(root).index(existing_elem)
                    text_changed = original_text != test
                    # 无原英文时仅添加 EN 注释、不改动原中文：需插入历史+EN 注释
                    need_insert_en_only = (
                        not text_changed and (en_test or (history and history.strip()))
                    )

                    if text_changed:
                        # 删除紧挨着元素的前一个 EN 注释（匹配具体内容）
                        if elem_index > 0 and en_test:
                            prev_child = root[elem_index - 1]
                            expected_en_text = f"EN: {en_test}"
                            if (
                                type(prev_child).__name__ == "_Comment"
                                and hasattr(prev_child, "text")
                                and prev_child.text
                                and prev_child.text.strip() == expected_en_text
                            ):
                                root.remove(prev_child)
                                elem_index -= 1
                        # 若再前一个节点是历史类注释（如「翻译内容: ...,新增于」或「原中文...更新于」），一并删除，避免重复堆积
                        if elem_index > 0:
                            prev_child = root[elem_index - 1]
                            if (
                                type(prev_child).__name__ == "_Comment"
                                and hasattr(prev_child, "text")
                                and prev_child.text
                            ):
                                t = prev_child.text.strip()
                                if "新增于" in t or "更新于" in t:
                                    root.remove(prev_child)
                                    elem_index -= 1

                        # 不写 history 进 XML（易含 --/—-> 破坏注释）；历史只留 CSV
                        # 添加新的英文注释（优先用 en_test，如无则用 test）
                        en_for_comment = en_test if en_test else test
                        if en_for_comment:
                            en_comment = processor.create_comment(
                                f"EN: {en_for_comment}"
                            )
                            root.insert(elem_index, en_comment)
                            elem_index += 1  # 调整索引
                    elif need_insert_en_only:
                        # 仅添加英文注释、不改动原中文：先删旧历史注释再插入 EN
                        if elem_index > 0:
                            prev_child = root[elem_index - 1]
                            if (
                                type(prev_child).__name__ == "_Comment"
                                and hasattr(prev_child, "text")
                                and prev_child.text
                            ):
                                t = prev_child.text.strip()
                                if "新增于" in t or "更新于" in t:
                                    root.remove(prev_child)
                                    elem_index -= 1
                        if en_test:
                            en_comment = processor.create_comment(f"EN: {en_test}")
                            root.insert(elem_index, en_comment)
                            elem_index += 1  # 调整索引

                    existing_elem.text = sanitize_xml(test)
                else:
                    # 添加新元素（不写 history 注释，避免破 XML）
                    # 添加英文注释（优先用 en_test，如无则用 test）
                    en_for_comment = en_test if en_test else test
                    if en_for_comment:
                        en_comment = processor.create_comment(
                            f"EN: {en_for_comment}"
                        )
                        root.append(en_comment)

                    # 创建新的翻译元素
                    processor.create_subelement(root, clean_key, sanitize_xml(test))

            # 无剩余 key（只剩注释或空根）：删除空文件，避免留下空壳 xml
            if not _language_data_has_keys(root):
                if output_file.exists():
                    try:
                        output_file.unlink()
                        logger.info("已删除空翻译文件: %s", output_file)
                        _remove_empty_parents(output_file.parent, stop_at=base_dir)
                    except OSError as e:
                        logger.warning("删除空翻译文件失败: %s (%s)", output_file, e)
                else:
                    logger.info("跳过写入空翻译文件: %s", output_file)
                continue

            # 保存更新后的文件
            success = processor.save_xml(root, output_file, pretty_print=True)
            if success:
                logger.info("成功保存文件: %s (%s 条翻译)", output_file, len(items))
            else:
                logger.error("保存文件失败: %s", output_file)

        # 单行合并结果（与 DefInjected 无写入时格式一致）
        def _hist(item):
            return (item[5] or "") if len(item) > 5 else ""

        updated_count = sum(1 for item in merged if "更新于" in _hist(item))
        new_count = sum(1 for item in merged if "新增于" in _hist(item))
        migrated_count = (merge_stats or {}).get("migrated_count", 0)
        if migrated_count == 0:
            migrated_count = sum(1 for item in merged if "已迁入原译文" in _hist(item))
        outdated_count = (merge_stats or {}).get("outdated_count", 0)
        if outdated_count == 0:
            outdated_count = sum(
                1
                for item in merged
                if "过时key，需删除" in _hist(item) or "重复key，需删除" in _hist(item)
            )
        unchanged_count = (merge_stats or {}).get("unchanged_count", 0)
        if unchanged_count == 0:
            unchanged_count = sum(1 for item in merged if not _hist(item).strip())
        total_processed = len(merged) + unchanged_count
        ui.print_success(
            f"合并 {sub_dir} → {total_processed} 条"
            f"（更新 {updated_count}，新增 {new_count}，迁移 {migrated_count}，"
            f"删除 {outdated_count}，不变 {unchanged_count}）"
        )
        if sub_dir == DEFINJECTED_DIR:
            self._resolve_aggregated_definjected_after_write(output_dir)

    def _save_translations_to_csv(
        self,
        keyed_translations: List[Tuple],
        def_translations: List[Tuple],
        output_dir: str,
        output_language: str,
        output_csv: Optional[str] = None,
    ) -> str:
        """保存翻译数据到CSV文件；无数据时不创建目录和文件。

        Args:
            keyed_translations: Keyed翻译数据列表
            def_translations: DefInjected翻译数据列表
            output_dir: 输出目录
            output_language: 输出语言
            output_csv: CSV文件名，默认为"translations.csv"

        Returns:
            str: CSV文件路径，无数据时返回空字符串
        """
        if not keyed_translations and not def_translations:
            return ""
        # 使用配置系统的功能生成输出路径
        config_manager = UserConfigManager.get_instance()
        csv_path = (
            config_manager.language_config.get_language_dir(output_dir, output_language)
            / output_csv
        )
        Path(csv_path).parent.mkdir(parents=True, exist_ok=True)

        with open_csv_writer(csv_path) as f:
            writer = csv.writer(f)
            writer.writerow(CSV_TRANSLATION_HEADER)

            # 合并所有翻译数据
            all_translations = []

            # 添加Keyed翻译数据
            for item in keyed_translations:
                if len(item) >= 4:
                    all_translations.append((*item[:4], "keyed"))

            # 添加DefInjected翻译数据
            for item in def_translations:
                if len(item) >= 4:
                    # 取前4个元素作为基础数据，添加类型标识
                    all_translations.append((*item[:4], "def"))

            # 使用进度条进行导出
            for _, item in ui.iter_with_progress(
                all_translations,
                prefix="导出CSV",
                description="",
            ):
                writer.writerow(item)

        ui.print_success(f"CSV → {Path(csv_path).name}")
        self.logger.debug("翻译数据已保存到CSV: %s", csv_path)

        # 记入历史：让提取生成的 CSV 出现在后续"Python机翻/导入翻译"的历史列表
        try:
            config_manager.path_manager.remember_path(PATH_HISTORY_IMPORT_CSV, str(csv_path))
        except (OSError, IOError, PermissionError) as e:
            self.logger.warning("无法记录CSV历史路径: %s, 错误: %s", csv_path, e)

        return str(csv_path)

    def incremental_mode(
        self,
        import_dir: str,
        import_language: str,
        output_dir: str,
        output_language: str,
        data_source_choice: str,
        has_input_keyed: bool,
        output_csv: str,
        input_keyed: Optional[List[Tuple]] = None,
        input_def: Optional[List[Tuple]] = None,
        import_label: Optional[str] = None,
        template_structure: Optional[str] = None,
    ) -> Tuple[List[Tuple], str]:
        """
        新增模式：若提供 input_keyed/input_def（多根合并后的数据），则不再从 import_dir 提取。
        import_label: 可选，当前组显示标签（如 "/", "1.6"），用于步骤提示及扫描输出。
        """
        self.logger.info("开始新增模式处理")
        ui.print_info("=== 新增模式：扫描对比现有内容 ===")

        if input_keyed is not None and input_def is not None:
            pass
        else:
            if import_label:
                ui.print_info(f"🔍 步骤1：提取输入数据 ({import_label})...")
            else:
                ui.print_info("🔍 步骤1：提取输入数据...")
            input_keyed, input_def = self.extract_all_translations(
                import_dir=import_dir,
                import_language=import_language,
                data_source_choice=data_source_choice,
                has_input_keyed=has_input_keyed,
                scan_label=import_label,
            )

        if not input_keyed and not input_def:
            ui.print_warning("未找到输入翻译数据")
            return [], ""

        ui.print_success(
            f"输入数据提取完成：Keyed {len(input_keyed)} 条，DefInjected {len(input_def)} 条"
        )

        # 步骤2：提取输出数据
        if import_label:
            ui.print_info(f"📋 步骤2：提取输出数据 ({import_label})...")
        else:
            ui.print_info("📋 步骤2：提取输出数据...")
        output_keyed, output_def = self.extract_all_translations(
            import_dir=output_dir,
            import_language=output_language,
            data_source_choice="definjected_only",
            has_input_keyed=has_input_keyed,
        )

        ui.print_info(
            f"输出数据提取完成：Keyed {len(output_keyed)} 条，DefInjected {len(output_def)} 条"
        )

        # 步骤3：新增翻译数据（只保留新增的部分）
        ui.print_info("🔍 步骤3：智能对比，筛选新增翻译数据...")

        # Keyed：直接按 key 比较
        keyed_new = self._filter_new_translations(input_keyed, output_keyed)

        # Def：输入、输出 key 需统一格式（含 def_type）才能正确比较
        input_def_for_cmp = add_def_type_prefix_to_definjected(
            normalize_input_rel_path_for_merge(input_def)
        )
        output_def_for_cmp = add_def_type_prefix_to_definjected(output_def)
        def_new = self._filter_new_translations(input_def_for_cmp, output_def_for_cmp)

        if not keyed_new and not def_new:
            ui.print_success("✅ 没有发现缺少的key，所有内容都已存在")
            return [], ""

        ui.print_success(
            f"发现新增翻译：Keyed {len(keyed_new)} 条，DefInjected {len(def_new)} 条"
        )

        # 新增项：rel_path=def_type/文件名，key 去除 def_type 供 DefInjected 写出
        def_new = apply_if_defs_by_type(
            def_new,
            template_structure or "original_structure",
            data_source_choice=data_source_choice,
        )
        def_new = strip_def_type_for_definjected_export(def_new)

        # 生成新增的模板文件
        ui.print_info("📝 生成新增的模板文件...")
        if keyed_new:
            ui.print_info("正在生成 Keyed 新增模板...")
            self._write_merged_translations(
                keyed_new, output_dir, output_language, KEYED_DIR
            )

        if def_new:
            ui.print_info("正在生成 DefInjected 新增模板...")
            self._write_merged_translations(
                def_new, output_dir, output_language, DEFINJECTED_DIR
            )

        # 保存新增的CSV文件
        ui.print_info("💾 保存新增的CSV文件...")
        csv_path = self._save_translations_to_csv(
            keyed_new,
            def_new,
            output_dir,
            output_language,
            output_csv,
        )

        total_new = len(keyed_new) + len(def_new)
        ui.print_success(f"新增模式完成！新增了 {total_new} 条翻译")
        ui.print_info(f"CSV文件：{csv_path}")

        return keyed_new + def_new, csv_path

    def _filter_new_translations(
        self, input_data: List[Tuple], output_data: List[Tuple]
    ) -> List[Tuple]:
        """
        筛选出新增的翻译数据（输入中存在但输出中不存在的key）

        Args:
            input_data: 输入翻译数据
            output_data: 输出翻译数据

        Returns:
            List[Tuple]: 新增的翻译数据列表
        """
        if not input_data:
            return []

        # 创建输出数据的key映射
        output_keys = {item[0] for item in output_data}

        # 筛选出新增的翻译
        new_translations = []
        for item in input_data:
            key = item[0]
            if key not in output_keys:
                # 为新增的翻译添加历史记录
                import datetime

                today = datetime.date.today().isoformat()
                new_item = item + (f"翻译内容: '{item[1]}',新增于{today}",)
                new_translations.append(new_item)

        return new_translations
