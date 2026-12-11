"""
环境自检（供 cli.py doctor 使用）。

每项返回 {name, status: ok|warn|fail, detail}。
只要有 fail 项，整体 ok=False；warn 不影响 ok（如 Java/Maven 仅在用 Java 翻译器时才需要）。
"""

import importlib
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
JAVA_JAR = (
    PROJECT_ROOT
    / "translate" / "core" / "java_translate" / "RimWorldBatchTranslate"
    / "target" / "rimworld-batch-translate-1.0.0-jar-with-dependencies.jar"
)
DEFAULT_WORKSHOP = Path(r"C:\Program Files (x86)\Steam\steamapps\workshop\content\294100")

REQUIRED_MODULES = {"yaml": "PyYAML", "colorama": "colorama", "lxml": "lxml"}
OPTIONAL_MODULES = {"deep_translator": "deep-translator（Google 翻译/修补）", "tqdm": "tqdm"}


def _check(name: str, status: str, detail: str) -> Dict[str, str]:
    return {"name": name, "status": status, "detail": detail}


def run_doctor() -> Dict[str, Any]:
    checks: List[Dict[str, str]] = []

    checks.append(_check(
        "python",
        "ok" if sys.version_info >= (3, 10) else "fail",
        f"{sys.version.split()[0]}（需要 >= 3.10）",
    ))

    for mod, pkg in REQUIRED_MODULES.items():
        try:
            importlib.import_module(mod)
            checks.append(_check(f"module:{mod}", "ok", pkg))
        except ImportError:
            checks.append(_check(f"module:{mod}", "fail", f"缺少依赖，请 pip install {pkg}"))

    for mod, desc in OPTIONAL_MODULES.items():
        try:
            importlib.import_module(mod)
            checks.append(_check(f"module:{mod}", "ok", desc))
        except ImportError:
            checks.append(_check(f"module:{mod}", "warn", f"可选依赖未安装：{desc}"))

    try:
        from user_config import UserConfigManager

        cfg = UserConfigManager.get_instance()
        lang = cfg.language_config.get_default_cn_language()
        checks.append(_check("config", "ok", f"用户配置可加载，中文语言目录: {lang}"))
    except Exception as e:  # pylint: disable=broad-except
        checks.append(_check("config", "fail", f"用户配置加载失败: {e}"))

    try:
        from glossary.custom import BASE_PATHS, CUSTOM_PATH, load_custom

        custom_n = len(load_custom(CUSTOM_PATH))
        checks.append(_check("glossary:custom", "ok", f"{CUSTOM_PATH.name} 共 {custom_n} 条"))
        missing = [p.name for p in BASE_PATHS if not p.is_file()]
        if missing:
            checks.append(_check("glossary:base", "warn", f"缺少基础词典: {', '.join(missing)}"))
        else:
            checks.append(_check("glossary:base", "ok", f"基础词典 {len(BASE_PATHS)} 个齐全"))
    except Exception as e:  # pylint: disable=broad-except
        checks.append(_check("glossary", "fail", f"术语表检查失败: {e}"))

    java = shutil.which("java")
    checks.append(_check(
        "java",
        "ok" if java else "warn",
        java or "未找到 java（仅 Java 翻译器需要）",
    ))
    mvn = shutil.which("mvn")
    checks.append(_check(
        "maven",
        "ok" if mvn else "warn",
        mvn or "未找到 mvn（仅重新构建 Java 翻译器时需要）",
    ))
    checks.append(_check(
        "java_jar",
        "ok" if JAVA_JAR.is_file() else "warn",
        str(JAVA_JAR) if JAVA_JAR.is_file() else "未构建（运行 RimWorldBatchTranslate/build.bat 生成）",
    ))

    checks.append(_check(
        "workshop_default",
        "ok" if DEFAULT_WORKSHOP.is_dir() else "warn",
        str(DEFAULT_WORKSHOP) if DEFAULT_WORKSHOP.is_dir() else "默认 Workshop 路径不存在（extract-batch 需传 --workshop）",
    ))

    tests_dir = PROJECT_ROOT / "tests"
    checks.append(_check(
        "tests",
        "ok" if tests_dir.is_dir() else "warn",
        f"测试目录: {tests_dir}" if tests_dir.is_dir() else "未找到 tests 目录",
    ))

    fails = [c for c in checks if c["status"] == "fail"]
    warns = [c for c in checks if c["status"] == "warn"]
    return {
        "ok": not fails,
        "fail_count": len(fails),
        "warn_count": len(warns),
        "python": sys.version.split()[0],
        "project_root": str(PROJECT_ROOT),
        "checks": checks,
    }
