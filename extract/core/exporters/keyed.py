"""
Keyed 导出器

专门用于导出 Keyed 格式的翻译文件
"""

from typing import Dict, List, Optional, Tuple
from pathlib import Path
from utils.constants import SUBDIR_TYPE_KEYED
from utils.logging_config import get_logger
from utils.ui_style import ui
from utils.lang_path_collision import (
    merge_groups_by_output_path,
    normalize_keyed_rel,
)
from .base import BaseExporter


class KeyedExporter(BaseExporter):
    """
    Keyed 导出器

    专门用于导出 Keyed 格式的翻译文件
    """

    def __init__(self, config=None):
        """
        初始化 Keyed 导出器

        Args:
            config: 配置对象，如果为 None 则使用默认配置
        """
        super().__init__(config)
        self.logger = get_logger(f"{__name__}.KeyedExporter")

    def export(self, translations: List[Tuple], output_dir: str, language: str) -> bool:
        """
        导出 Keyed 翻译数据

        Args:
            translations: 翻译数据列表
            output_dir: 输出目录
            language: 语言代码

        Returns:
            bool: 是否成功
        """
        return self.export_keyed_template(output_dir, language, translations)

    def export_keyed_template(
        self,
        output_dir: str,
        output_language: str,
        def_translations: List[Tuple],
        prefix: Optional[str] = None,
    ) -> None:
        """
        导出 Keyed 翻译模板，按文件分组生成 XML 文件。
        保留相对 Keyed 的子目录；若不同源路径落到同一输出路径，按 key 合并而非整文件覆盖。
        """
        self.logger.info("导出 Keyed 翻译模板")

        keyed_path = self._create_output_directory(
            output_dir, output_language, SUBDIR_TYPE_KEYED
        )

        raw_groups = self._group_by_file_path(def_translations)

        def _on_collision(out_rel: str, src: str, first: str) -> None:
            self.logger.warning(
                "Keyed 输出路径碰撞，已按 key 合并: %s ← [%s] 与 [%s]",
                out_rel,
                first,
                src,
            )
            ui.print_warning(f"Keyed 同名路径已合并: {out_rel}")

        def _on_key_conflict(out_rel: str, key: object, _old, _new) -> None:
            self.logger.warning(
                "Keyed 同路径下 key 重复，保留先出现的: %s @ %s", key, out_rel
            )

        file_groups = merge_groups_by_output_path(
            raw_groups,
            normalize_path=normalize_keyed_rel,
            item_key=lambda it: it[0],
            on_collision=_on_collision,
            on_key_conflict=_on_key_conflict,
        )

        for _, (rel_out, translations) in ui.iter_with_progress(
            file_groups.items(),
            prefix=prefix or "生成Keyed",
            description="",
        ):
            if not translations:
                continue

            output_file = keyed_path / Path(rel_out)
            output_file.parent.mkdir(parents=True, exist_ok=True)

            root = self.processor.create_element("LanguageData")

            for key, text, _ in sorted(translations, key=lambda x: x[0]):
                comment = self.processor.create_comment(f"EN: {text}")
                root.append(comment)
                self.processor.create_subelement(root, key, text)

            success = self._save_xml_file(root, str(output_file))
            if success:
                self._log_export_stats(str(output_file), len(translations), "Keyed")

    def _group_by_file_path(
        self, def_translations: List[Tuple]
    ) -> Dict[str, List[Tuple]]:
        """按 file_path 分组翻译数据"""
        file_groups: Dict[str, List[Tuple]] = {}
        for item in def_translations:
            key, text, tag, file_path = item[:4]
            file_groups.setdefault(file_path or "Keyed.xml", []).append(
                (key, text, tag)
            )
        return file_groups
