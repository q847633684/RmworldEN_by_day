"""
清理过时/重复 key 模块

扫描 DefInjected 与 Keyed 下的 XML，删除带有「过时key，需删除」或「重复key，需删除」注释的条目及其注释。
"""

from pathlib import Path
from typing import Tuple
from utils.constants import SUBDIR_TYPE_DEFINJECTED, SUBDIR_TYPE_KEYED
from utils.logging_config import get_logger
from utils.ui_style import ui
from utils.utils import XMLProcessor
from user_config import UserConfigManager

logger = get_logger(__name__)

# 需删除的注释标记（与 merger 中写入的文案一致）
MARKER_OUTDATED = "过时key，需删除"
MARKER_DUPLICATE = "重复key，需删除"


def _is_comment(node) -> bool:
    """判断节点是否为注释节点（lxml Comment 的 tag 非字符串）"""
    if not hasattr(node, "tag"):
        return False
    # lxml.etree.Comment 的 tag 是 Comment 类型，不是 str
    return not isinstance(node.tag, str)


def _is_element(node) -> bool:
    """判断节点是否为普通元素（非注释）"""
    return hasattr(node, "tag") and isinstance(node.tag, str)


def _cleanup_one_file(processor: XMLProcessor, xml_path: Path) -> int:
    """
    清理单个 XML 文件中带「过时key，需删除」或「重复key，需删除」的注释及其紧邻的 key 元素。
    返回本文件删除的条目数（每对 注释+元素 计为 1）。
    """
    tree = processor.parse_xml(str(xml_path))
    if tree is None:
        return 0
    root = tree.getroot()
    children = list(root)
    to_remove = []
    for i in range(len(children) - 1):
        curr = children[i]
        next_node = children[i + 1]
        if not _is_comment(curr) or not _is_element(next_node):
            continue
        text = (getattr(curr, "text", None) or "").strip()
        if MARKER_OUTDATED in text or MARKER_DUPLICATE in text:
            to_remove.append(curr)
            to_remove.append(next_node)
    for node in to_remove:
        root.remove(node)
    if not to_remove:
        return 0
    pairs = len(to_remove) // 2
    if processor.save_xml(root, str(xml_path), pretty_print=True):
        logger.info("已清理 %s：删除 %d 条", xml_path.name, pairs)
        return pairs
    logger.warning("保存失败: %s", xml_path)
    return 0


def cleanup_mod_outdated_keys(
    mod_dir: str,
    language: str = None,
) -> Tuple[int, int]:
    """
    清理指定目录下所有 Languages/<language> 中 DefInjected/Keyed 的过时/重复 key。
    会递归包含 Mods/… 等多内容根。

    Args:
        mod_dir: 模组根或汉化包版本槽下的模组目录
        language: 语言目录名，默认从配置读取 cn_language

    Returns:
        (删除的条目总数, 涉及的文件数)
    """
    config = UserConfigManager.get_instance()
    if language is None:
        language = config.language_config.get_default_cn_language()
    base = Path(mod_dir)
    if not base.is_dir():
        logger.warning("目录不存在: %s", mod_dir)
        return 0, 0

    lang_lower = language.lower()
    lang_dirs = []
    for p in base.rglob("Languages"):
        if not p.is_dir() or p.name != "Languages":
            continue
        for child in p.iterdir():
            if child.is_dir() and child.name.lower() == lang_lower:
                lang_dirs.append(child)

    if not lang_dirs:
        # 兼容：直接就是 Languages/<lang>
        direct = config.language_config.get_language_dir(mod_dir, language)
        if direct.exists():
            lang_dirs.append(Path(direct))

    if not lang_dirs:
        logger.warning("语言目录不存在: %s / Languages/%s", mod_dir, language)
        return 0, 0

    processor = XMLProcessor()
    total_deleted = 0
    files_modified = 0
    di_name = config.language_config.get_value("definjected_dir", "DefInjected")
    keyed_name = config.language_config.get_value("keyed_dir", "Keyed")

    for lang_dir in lang_dirs:
        for subdir_name in (di_name, keyed_name, SUBDIR_TYPE_DEFINJECTED, SUBDIR_TYPE_KEYED):
            subdir = lang_dir / subdir_name
            if not subdir.is_dir():
                continue
            for xml_path in subdir.rglob("*.xml"):
                try:
                    n = _cleanup_one_file(processor, xml_path)
                    if n > 0:
                        total_deleted += n
                        files_modified += 1
                        # 删光后去掉空文件
                        tree = processor.parse_xml(str(xml_path))
                        if tree is not None:
                            root = tree.getroot()
                            has_elem = any(
                                isinstance(getattr(c, "tag", None), str)
                                for c in list(root)
                            )
                            if not has_elem:
                                try:
                                    xml_path.unlink()
                                except OSError:
                                    pass
                except Exception as e:
                    logger.exception("清理文件时出错 %s: %s", xml_path, e)

    return total_deleted, files_modified


def handle_cleanup_outdated_keys():
    """交互式执行：选择模组目录后清理过时/重复 key"""
    from utils.interaction import select_mod_path_with_version_detection
    from utils.interaction import confirm_action

    logger_local = get_logger(f"{__name__}.handle_cleanup_outdated_keys")
    ui.print_section_header("清理过时/重复 key", ui.Icons.SETTINGS)
    ui.print_info("将删除带有「过时key，需删除」或「重复key，需删除」注释的条目。")

    result = select_mod_path_with_version_detection(allow_multidlc=False)
    if not result:
        return
    mod_dir = result if isinstance(result, str) else result[0]
    config = UserConfigManager.get_instance()
    language = config.language_config.get_default_cn_language()

    if not confirm_action(f"确认清理模组内 {language} 的过时/重复 key？"):
        ui.print_warning("已取消")
        return

    try:
        total, files = cleanup_mod_outdated_keys(mod_dir, language)
        if total > 0:
            ui.print_success(f"清理完成：共删除 {total} 条，涉及 {files} 个文件。")
        else:
            ui.print_info("未发现需删除的过时/重复 key。")
    except Exception as e:
        ui.print_error(f"清理失败: {e}")
        logger_local.exception("清理过时/重复 key 失败")


def handle_resolve_aggregated_definjected():
    """
    交互式：清理 DefInjected 下旧聚合文件 DefType.xml 与新 basename 并存。
    可将汉化包根、版本槽或单个模组目录作为扫描根。
    """
    from utils.interaction import confirm_action, safe_input
    from extract.sync_to_zh_pack import resolve_aggregated_definjected_tree

    logger_local = get_logger(f"{__name__}.handle_resolve_aggregated_definjected")
    ui.print_section_header("合并旧 DefType.xml 到新文件名", ui.Icons.SETTINGS)
    ui.print_info(
        "当同目录同时存在 GoodwillSituationDef.xml（旧聚合）与 "
        "MemeCompatibility_Sex.xml（新 basename）时："
    )
    ui.print_info("  · 把旧文件中的中文迁入新文件")
    ui.print_info("  · 删除旧的 DefType.xml 聚合文件")
    ui.print_info("可输入汉化包根、1.6/1.7 槽，或单个模组目录。")

    raw = safe_input(ui.get_input_prompt("请输入要扫描的目录", options="q 退出"))
    if not raw or raw.strip().lower() == "q":
        return
    root = Path(raw.strip().strip('"'))
    if not root.is_dir():
        ui.print_error(f"目录不存在: {root}")
        return
    if not confirm_action(f"确认扫描并处理？\n  {root}"):
        ui.print_warning("已取消")
        return
    try:
        st = resolve_aggregated_definjected_tree(root)
        if st["deleted_agg"] or st["migrated_keys"]:
            ui.print_success(
                f"完成：处理 {st['dirs']} 个目录，迁入 {st['migrated_keys']} 个 key，"
                f"更新 {st['updated_files']} 个文件，删除 {st['deleted_agg']} 个旧聚合文件。"
            )
        else:
            ui.print_info("未发现需要处理的旧 DefType.xml 并存。")
    except Exception as e:
        ui.print_error(f"处理失败: {e}")
        logger_local.exception("合并旧 DefType.xml 失败")
