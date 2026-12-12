"""
汉化包翻译校验（非交互）
供命令行 `cli.py check` 与 `cli.py aggregate --check` 使用。

检查项：
- 是否存在至少一个 XML 文件（xml_files == 0 时 ok=False，避免假绿灯）
- 解析错误：Languages/<中文>/**/*.xml 是否都能被 XML 解析（失败则 ok=False）
- 重复 Keyed 键：同一键出现在多个文件中；译文相同仅计数，译文不同则列出（仅警告）
"""

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MAX_LISTED_DIFFERENT_KEYS = 50
IGNORED_DIRS = {".git", ".git-rewrite", ".vs", ".vscode", "__pycache__"}


def _find_lang_dirs(root: Path, lang: str, recursive: bool) -> List[Path]:
    if not recursive:
        d = root / "Languages" / lang
        return [d] if d.is_dir() else []
    found: List[Path] = []
    for lp in sorted(root.rglob("Languages")):
        if not lp.is_dir() or any(p in IGNORED_DIRS for p in lp.relative_to(root).parts):
            continue
        d = lp / lang
        if d.is_dir():
            found.append(d)
    return found


def check_chinese_translations(
    root_dir: str,
    language: Optional[str] = None,
    recursive: bool = False,
) -> Dict[str, Any]:
    """
    校验 root_dir 下的中文翻译文件。

    Args:
        root_dir: 汉化包根目录
        language: 语言目录名，默认从配置读取
        recursive: False 只查 <root>/Languages/<lang>；True 递归查所有子目录（含版本目录 1.7/...）
    """
    from user_config import UserConfigManager

    config = UserConfigManager.get_instance()
    lang = language or config.language_config.get_default_cn_language()
    keyed_name = config.language_config.get_value("keyed_dir", "Keyed")

    root = Path(root_dir)
    lang_dirs = _find_lang_dirs(root, lang, recursive=recursive)

    parse_errors: List[Dict[str, str]] = []
    xml_count = 0
    key_entries: Dict[str, List[Tuple[str, str]]] = {}

    for lang_dir in lang_dirs:
        for xml_file in sorted(lang_dir.rglob("*.xml")):
            xml_count += 1
            try:
                ET.parse(xml_file)
            except ET.ParseError as e:
                parse_errors.append({"file": _rel(xml_file, root), "error": str(e)})

        keyed_dir = lang_dir / keyed_name
        if keyed_dir.is_dir():
            for xml_file in sorted(keyed_dir.rglob("*.xml")):
                try:
                    tree = ET.parse(xml_file)
                except ET.ParseError:
                    continue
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

    warning: Optional[str] = None
    if xml_count == 0:
        warning = (
            f"未找到任何 XML 文件（语言目录: Languages/{lang}"
            + ("）" if recursive else "；若翻译在版本子目录请加 --recursive）")
        )

    return {
        "ok": xml_count > 0 and not parse_errors,
        "recursive": recursive,
        "lang_dirs_checked": len(lang_dirs),
        "xml_files": xml_count,
        "warning": warning,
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
