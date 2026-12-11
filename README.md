# RmworldEN_by_day — AI / CLI Reference

Non-interactive CLI for RimWorld localization tasks. All commands live in `cli.py`.

## Rules

- Always use `python cli.py <COMMAND> ... --json` from repo root.
- Do NOT run `main.py` (interactive menu) or interactive `handle_*` functions.
- `--json` guarantees pure JSON on `stdout`; progress/logs go to `stderr`.
- Exit codes: `0` success, `1` error / check failed, `2` invalid CLI args.
- Windows PowerShell: use `;` instead of `&&`.

## Command Table

| Command | Required | Optional | Returns (`ok` + ...) |
|---|---|---|---|
| `aggregate` | `--root DIR` | `--versions V ...`, `--include-root`, `--language L`, `--delete-existing`, `--check` | `keyed_files`, `definjected_files`, `check` |
| `check` | `--root DIR` | `--language L` | `xml_files`, `parse_errors`, `duplicate_keys_same_value`, `duplicate_keys_different_value_count`, `duplicate_keys_different_value` |
| `import-csv` | `--root DIR`, `--csv FILE` | `--language L` | `success`, `total`, `failed` |
| `import-template` | `--csv FILE` | `--mod-dir DIR`, `--language L`, `--no-merge` | `csv`, `mod_dir`, `language` |
| `extract-batch` | `--workshop DIR`, `--version V`, `--output DIR` | `--workers 1-8` (default 4) | `found`, `success`, `failed`, `output_dir` |
| `extract` | `--mod-dir DIR`, `--output DIR` | `--version V` | `mod_dir`, `output_dir`, `csv_path` |
| `migrate` | `--old-dirs DIR ...`, `--new-dir DIR` | `--language L`, `--only-fill-empty`, `--flat` | `updated_files` |
| `cleanup-keys` | `--root DIR` | `--language L` | `deleted_entries`, `modified_files` |
| `resolve-definjected` | `--root DIR` | — | `dirs`, `migrated_keys`, `updated_files`, `deleted_agg` |
| `scan-untranslated` | `--root DIR`, `--out-dir DIR` | `--chunk-size`, `--force`, `--include-root`, `--language L` | `untranslated_total`, `todo_files` |
| `apply-tsv` | `--work-dir DIR`, `--root DIR` | `--apply` (default dry-run) | `stats`, `mismatches`, `backup_dir` |
| `glossary search` | `--query Q` | `--exact`, `--limit N`, `--no-base` | `results[{source,english,chinese}]` |
| `glossary set` | `--en E`, `--zh Z` | `--context`, `--note` | `result` (added/updated), `overrides_base` |
| `glossary delete` | `--en E` | — | `removed` |
| `glossary import` | `--tsv FILE` | — | `added`, `updated`, `skipped` |

## Non-Interactive Python Cores (for custom scripts)

- `batch.handler.aggregate_chinese_translations_to_root(root_dir, versions=None, language=None, include_root=True, delete_existing=False)`
- `batch.handler.batch_import_from_csv(output_base_path, csv_path, language=None)`
- `batch.checks.check_chinese_translations(root_dir, language=None)`
- `extract.batch_extract.run_batch_vanilla_extract(vanilla_list, batch_version, output_base_path, max_workers=4)`
- `extract.workflow.handler.handle_extract(batch_mod_dir=..., batch_output_dir=..., batch_version=...)`
- `import_template.importers.import_translations(csv_path, mod_dir, merge=True, auto_create_templates=True, language=None)`
- `import_template.importers.migrate_translations_to_new(old_base_dirs, new_base_dir, language=None, only_fill_empty=False, use_scope_mapping=True)`
- `extract.cleanup_outdated_keys.cleanup_mod_outdated_keys(mod_dir, language=None)`
- `extract.sync_to_zh_pack.resolve_aggregated_definjected_tree(root_path)`

## Tests

```powershell
python -m pytest -q
```
