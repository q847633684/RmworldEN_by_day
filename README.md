# RmworldEN_by_day — AI / CLI Reference

Non-interactive CLI for RimWorld localization tasks. All commands live in `cli.py`.

## Rules

- Always use `python cli.py <COMMAND> ... --json` from repo root.
- Do NOT run `main.py` (interactive menu) or interactive `handle_*` functions.
- `--json` guarantees pure JSON on `stdout` (including arg errors); progress/logs go to `stderr`.
- Exit codes: `0` success, `1` error / check failed, `2` invalid CLI args.
- Windows PowerShell: use `;` instead of `&&`.
- LoadFolders packs (e.g. rjw-zh): the version tree (`1.6/`, `1.7/`) is the source of truth. Use `pack-audit`, `resolve-filename-collisions`, and `sync-to-zh-pack` (reads `collision_map.json` + `LoadFolders.xml`). Do not create a root `Languages/` copy.

## Command Table

| Command | Required | Optional | Returns (`ok` + ...) |
|---|---|---|---|
| `check` | `--root DIR` | `--language L`, `--recursive` / `--all` | `recursive`, `lang_dirs_checked`, `xml_files`, `warning`, `parse_errors`, `duplicate_keys_*` |
| `import-csv` | `--root DIR`, `--csv FILE` | `--language L` | `success`, `total`, `failed` |
| `import-template` | `--csv FILE` | `--mod-dir DIR`, `--language L`, `--no-merge` | `csv`, `mod_dir`, `language` |
| `extract-batch` | `--workshop DIR`, `--version V`, `--output DIR` | `--workers 1-8`, `--prefix STR` (default `Vanilla`) | `found`, `success`, `failed`, `output_dir` |
| `extract` | `--mod-dir DIR`, `--output DIR` | `--version V` | `mod_dir`, `output_dir`, `csv_path` |
| `migrate` | `--old-dirs DIR ...`, `--new-dir DIR` | `--language L`, `--only-fill-empty`, `--flat` | `updated_files` |
| `cleanup-keys` | `--root DIR` | `--language L` | `deleted_entries`, `modified_files` |
| `resolve-definjected` | `--root DIR` | — | `dirs`, `migrated_keys`, `updated_files`, `deleted_agg` |
| `scan-untranslated` | `--root DIR`, `--out-dir DIR` | `--chunk-size`, `--force`, `--include-root`, `--no-hints`, `--language L` | `untranslated_total`, `todo_files`, `hint_files`, `parse_errors` |
| `apply-tsv` | `--work-dir DIR`, `--root DIR` | `--apply`, `--strict` | `mode`, `strict`, `stats`, `unknown_idx_count`, `parse_failures`, `mismatch_count`, `mismatches`, `lint_error_count`, `lint_errors`, `backup_dir` |
| `glossary search` | `--query Q` \| `--queries Q...` \| `--from-tsv FILE` | `--exact`, `--limit N`, `--no-base` | `results` (or `custom` + `official` for `--from-tsv`) |
| `glossary set` | `--en E`, `--zh Z` | `--context`, `--note` | `result` (added/updated), `overrides_base` |
| `glossary delete` | `--en E` | — | `removed` |
| `glossary import` | `--tsv FILE` | — | `added`, `updated`, `skipped` |
| `glossary audit` | — | `--work-dir DIR` | `custom_vs_base_count`, `self_forbidden_count`, `work_violations` |
| `apply-tsv` 报告 | (同上) | `--report PATH` | `change_count`, `report`, `written_files`, `blocked_reason` |
| `restore` | `--work-dir DIR`, `--root DIR` | `--backup-dir DIR`, `--apply` | `backup_dir`, `file_count`, `restored` |
| `doctor` | — | — | `ok`, `checks[]` |
| `translate` | `--csv FILE` | `--out FILE`, `--engine auto\|java\|python` | `ok`, `output` |
| `restore-placeholders` | `--csv FILE` | — | `ok`, `restored_count` |
| `repair` | `--folder DIR` | `--language L` | `fixed_count` |
| `pack-audit` | `--root DIR` | `--language L` | `missing_on_disk`, `orphan_lang_trees`, `root_languages_present`, `same_rel_path_collisions`, `conflicting_keys`, `sync_map_drift` |
| `resolve-filename-collisions` | `--root DIR` | `--language L`, `--apply` | `renames`, `skipped`, `map_path` |
| `sync-to-zh-pack` | `--extract-root DIR`, `--zh-root DIR` | `--manifest FILE` | `mods`, `report_path` |
| `extract-to-pack` | `--modlist FILE`, `--zh-root DIR`, `--version V` | `--output DIR`, `--filter-regex RE`, `--apply-renames`, `--no-backup` | `extract`, `backup_dir`, `unmapped`, `new_key_count`, `rename_count`, `audit_summary` |
| `merge-lang-tree` | `--root DIR`, `--from REL`, `--to REL` | `--language L`, `--keep-source`, `--apply` | `copy_files`, `merge_files`, `conflicts`, `deleted` |

## Tests

```powershell
python -m pytest -q
```
