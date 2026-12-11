"""
汉化包根目录校验（非交互）
供命令行 `cli.py aggregate --check` 使用，检查汇总后的中文翻译是否可用。

检查项：
- 解析错误：Languages/<中文>/**/*.xml 是否都能被 XML 解析（失败则 ok=False）
- 重复 Keyed 键：同一键出现在多个文件中；译文相同仅计数，译文不同则列出（仅警告）
"""

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MAX_LISTED_DIFFERENT_KEYS = 50


def check_chinese_translations(
    root_dir: str, language: Optional[str] = None
) -> Dict[str, Any]:
    """
    校验 root_dir/Languages/<language> 下的中文翻译文件。

    Returns:
        {
            "ok": 无解析错误为 True,
            "xml_files": 检查的 XML 文件数,
            "parse_errors": [{"file", "error"}, ...],
            "duplicate_keys_same_value": 重复键且译文相同的数量,
            "duplicate_keys_different_value_count": 重复键且译文不同的数量,
            "duplicate_keys_different_value": 前 N 个译文不同的重复键详情,
        }
    """
    from user_config import UserConfigManager

    config = UserConfigManager.get_instance()
    lang = language or config.language_config.get_default_cn_language()
    keyed_name = config.language_config.get_value("keyed_dir", "Keyed")

    root = Path(root_dir)
    lang_dir = root / "Languages" / lang

    parse_errors: List[Dict[str, str]] = []
    xml_count = 0
    if lang_dir.is_dir():
        for xml_file in sorted(lang_dir.rglob("*.xml")):
            xml_count += 1
            try:
                ET.parse(xml_file)
            except ET.ParseError as e:
                parse_errors.append({"file": _rel(xml_file, root), "error": str(e)})

    # 收集 Keyed 中的 键 -> [(文件, 译文)]
    key_entries: Dict[str, List[Tuple[str, str]]] = {}
    keyed_dir = lang_dir / keyed_name
    if keyed_dir.is_dir():
        for xml_file in sorted(keyed_dir.rglob("*.xml")):
            try:
                tree = ET.parse(xml_file)
            except ET.ParseError:
                continue  # 解析错误已在上面记录
            rel = _rel(xml_file, root)
            for child in tree.getroot():
                value = (child.text or "").strip()
                key_entries.setdefault(child.tag, []).append((rel, value))

    same_count = 0
    different: List[Dict[str, Any]] = []
    for key, entries in key_entries.items():
        if len(entries) < 2:
            continue
        if len({value for _, value in entries}) == 1:
            same_count += 1
        else:
            different.append(
                {
                    "key": key,
                    "entries": [{"file": f, "value": v} for f, v in entries],
                }
            )

    return {
        "ok": not parse_errors,
        "xml_files": xml_count,
        "parse_errors": parse_errors,
        "duplicate_keys_same_value": same_count,
        "duplicate_keys_different_value_count": len(different),
        "duplicate_keys_different_value": different[:MAX_LISTED_DIFFERENT_KEYS],
    }


def _rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")
