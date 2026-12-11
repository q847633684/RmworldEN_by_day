# 未翻译条目工作流（scan-untranslated / apply-tsv）

实现：`batch/untranslated.py`；入口：`cli.py`；单元测试：`tests/test_untranslated.py`。
（旧工作区 `work/zh_todo/` 已由 `logs/` 迁出，不再被 `.gitignore` 忽略，其中的数据与旧脚本可纳入版本库；本文件是正式记录。）

## 命令

```
python cli.py scan-untranslated --root "<汉化包根>" --out-dir "<新工作目录>" --json
python cli.py apply-tsv --work-dir "<工作目录>" --root "<汉化包根>" --json          # 干跑
python cli.py apply-tsv --work-dir "<工作目录>" --root "<汉化包根>" --apply --json  # 写入（自动备份）
```

## 判定规则

- 扫描范围：`<root>/**/Languages/<语言>/{DefInjected,Keyed}/**/*.xml`，**跳过根目录顶层 `Languages/`**（汇总副本，与版本目录源文件重复）。`--include-root` 可改为包含。
- 未翻译：单行元素 `<tag>值</tag>`，值不含中文、含英文字母、不含子元素。
- 只处理单行元素，多行值会被跳过。

## 工作区格式

- `all.json`：`[{file, line, tag, en, idx}]`，权威索引，`idx` 全局唯一。
- `todo_NN.tsv`：`idx<TAB>tag<TAB>en`，供翻译。
- `zh_NN.tsv`：`idx<TAB>tag<TAB>zh`（旧两列 `idx<TAB>zh` 也兼容）。

## 回写语义（`apply-tsv`）

| stats 字段 | 含义 |
|---|---|
| `changed` | 将写入的条目 |
| `identity` | 译文与原文相同，跳过 |
| `already_applied` | 文件中已是该译文，幂等跳过 |
| `kept_existing` | 文件已是另一版中文（多为人工修改），**不覆盖** |
| `no_translation` | 工作区无该 idx 的译文 |
| `mismatch` | 既非原文也非中文，或行结构不符，需人工查看 |

写入前：整文件 XML 解析校验；保留 UTF-8 BOM 与 CRLF/LF；原文件备份到 `<工作目录>/backup/<时间戳>/`。

## 验证记录（2026-12-12，Vanilla-Expanded-ZH）

| 项目 | 结果 |
|---|---|
| 扫描 XML 文件数 | 3504 |
| 版本目录下未翻译条目 | 1321（顶层副本 1321 条已排除，否则会重复计数） |
| 旧 `work/zh_todo/all.json` 条目 | 2693，其中 2485 已是该译文，151 已被人工改为其他中文，57 为原文相同 |
| 旧 `zh_*.tsv` 干跑 | `ok: true`，`mismatch: 0`，`parse_failures: 0`，`unknown_idx: 0` |
| 单元测试 | `tests/test_untranslated.py` 6 项通过（BOM/CRLF、转义、幂等、保留人工修改、两列格式） |

注：验证时未对 Steam 中的模组目录执行 `--apply`。

## 已知限制

- RulePack 行（`li`、`rulesStrings`）会被纳入；人名、地名可以写回原文（会被当作 identity 跳过）。
- 占位符 `[...]`、`{0}`、`-&gt;` 语法需保持原样。
