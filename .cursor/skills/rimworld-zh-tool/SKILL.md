---
name: rimworld-zh-tool
description: >-
  Operate the user's Day Translation RimWorld localization tool
  (RmworldEN_by_day) via cli.py to extract translations, import CSVs, migrate
  old translations, clean outdated keys, resolve DefInjected, check XML,
  query/update glossary, scan/apply untranslated TSVs, and aggregate
  ChineseSimplified XML files to a mod pack root. Use when the user mentions
  their RimWorld translation tool, RmworldEN_by_day, extracting/importing
  RimWorld mod translations, or aggregating/checking Chinese translations.
---

# RmworldEN_by_day (AI Quick Reference)

- **CWD**: `C:/Users/21061/Desktop/RmworldEN_by_day`
- **Entrypoint**: `python cli.py <COMMAND> ... --json`
- **Never run**: `main.py` or interactive `handle_*` functions (they call `input()`).
- **Contract**: `--json` writes ONLY JSON to `stdout` (logs go to `stderr`), including arg errors (`exit_code: 2`). Exit codes: `0`=ok, `1`=business/check error, `2`=arg error.
- **Shell**: PowerShell on Windows — chain commands with `;`, never `&&`.

## Commands

| Command | Required args | Optional args | Key JSON fields (`ok: bool`) |
|---|---|---|---|
| `aggregate` | `--root DIR` | `--versions VER ...` `--include-root` `--language LANG` `--delete-existing` `--check` | `keyed_files`, `definjected_files`, `check{...}` |
| `check` | `--root DIR` | `--language LANG` `--recursive` / `--all` | `recursive`, `lang_dirs_checked`, `xml_files`, `warning`, `parse_errors[]`, `duplicate_keys_same_value`, `duplicate_keys_different_value_count`, `duplicate_keys_different_value[]` |
| `import-csv` | `--root DIR` `--csv FILE` | `--language LANG` | `success`, `total`, `failed[]` |
| `import-template` | `--csv FILE` | `--mod-dir DIR` `--language LANG` `--no-merge` | `csv`, `mod_dir`, `language` |
| `extract-batch` | `--workshop DIR` `--version VER` `--output DIR` | `--workers 1-8` (default 4) `--prefix STR` (default `Vanilla`; `""` = all) | `found`, `success`, `failed[{mod,mod_dir,reason}]`, `output_dir` |
| `extract` | `--mod-dir DIR` `--output DIR` | `--version VER` | `mod_dir`, `output_dir`, `csv_path` |
| `migrate` | `--old-dirs DIR ...` `--new-dir DIR` | `--language LANG` `--only-fill-empty` `--flat` | `updated_files` |
| `cleanup-keys` | `--root DIR` | `--language LANG` | `deleted_entries`, `modified_files` |
| `resolve-definjected` | `--root DIR` | — | `dirs`, `migrated_keys`, `updated_files`, `deleted_agg` |
| `scan-untranslated` | `--root DIR` `--out-dir DIR` | `--chunk-size 250` `--force` `--include-root` `--no-hints` `--language L` | `untranslated_total`, `todo_files[]`, `hint_files[]`, `parse_errors[]` |
| `apply-tsv` | `--work-dir DIR` `--root DIR` | `--apply` (omit = dry-run) `--strict` (block write on lint errors) `--report PATH` (Markdown change report) | `mode`, `strict`, `stats{changed,identity,already_applied,kept_existing,no_translation,mismatch,files_changed}`, `written_files`, `blocked_reason`, `change_count`, `report`, `unknown_idx_count`, `parse_failures[]`, `mismatch_count`, `mismatches[]`, `lint_error_count`, `lint_errors[]`, `backup_dir` |
| `restore` | `--work-dir DIR` `--root DIR` | `--backup-dir DIR` (default: latest) `--apply` (omit = preview) | `backup_dir`, `file_count`, `restored`, `files[]` |
| `doctor` | — | — | `ok`, `fail_count`, `warn_count`, `checks[{name,status,detail}]` |
| `translate` | `--csv FILE` | `--out FILE` `--engine auto\|java\|python` | `ok`, `output`, `error` (needs Java jar or API config) |
| `restore-placeholders` | `--csv FILE` | — | `ok`, `restored_count`, `error` (CSV needs key/text/translated columns) |
| `repair` | `--folder DIR` | `--language LANG` (default `ChineseSimplified`) | `fixed_count` (uses Google re-translation via deep-translator) |
| `glossary audit` | — | `--work-dir DIR` | `ok`, `custom_count`, `custom_vs_base_count`, `self_forbidden_count`, `work_violation_count`, `work_violations[{reason: TERM_NOT_USED \| FORBIDDEN_TERM_USED,...}]` |

## Specialized Sub-skills (read these for their workflows)

- `rimworld-translate-chunk`: translate one `todo_NN.tsv` → `zh_NN.tsv`, dry-run, lint, apply.
- `rimworld-glossary-curation`: add/correct terms, batch import, conflict and consistency audit.
- `rimworld-pack-verify`: acceptance checklist after any write (doctor, check, audit, tests, backups).
- Rule `rimworld-xml.mdc`: applies automatically when editing `Languages/**/*.xml`.

## Glossary (Terminology) — SQLite-cached (`.cache/glossary.db`)

| Action | Command |
|---|---|
| Single / Batch / TSV search | `python cli.py glossary search (--query Q \| --queries Q1 Q2 ... \| --from-tsv todo_00.tsv) [--exact] [--limit N] [--no-base] --json` |
| Add or correct (same EN overwrites) | `python cli.py glossary set --en "<EN>" --zh "<ZH>" [--context C] [--note N] --json` |
| Delete | `python cli.py glossary delete --en "<EN>" --json` |
| Batch import TSV (`english<TAB>chinese[<TAB>context[<TAB>note]]`) | `python cli.py glossary import --tsv <file> --json` |
| Consistency audit (custom vs base; `--work-dir` also checks translations) | `python cli.py glossary audit [--work-dir <work>] --json` |

Rules:
- Custom table `user_config/config/custom_glossary.yaml` has highest priority. Base dicts (`official_game_terms`, `general_dictionary`, `adult_dictionary`, `artist_dictionary`) contain wrong/context-free entries; never trust them blindly.
- When the user corrects a translation or confirms a term, immediately run `glossary set` (no need to ask).

## Translate Untranslated Entries (AI Workflow)

1. `python cli.py scan-untranslated --root "<pack>" --out-dir "<work>" --json` → generates `todo_NN.tsv` + `hints_NN.json` (pre-extracted custom + official terms per chunk).
2. For each `todo_NN.tsv` (`idx<TAB>tag<TAB>en`), read `hints_NN.json` for term constraints, then write `zh_NN.tsv` (`idx<TAB>tag<TAB>zh`), same rows/order. Never alter `idx` or `tag` (a wrong `tag` triggers `TSV_TAG_MISMATCH` and blocks write).
3. `python cli.py apply-tsv --work-dir "<work>" --root "<pack>" --strict --json` (dry-run). Fix any `mismatches` or `lint_errors` until `ok: true`.
4. `python cli.py apply-tsv --work-dir "<work>" --root "<pack>" --strict --apply --json`. Originals are backed up to `<work>/backup/<timestamp>/`.
5. `python cli.py check --root "<pack>" --recursive --json` to verify all version-tree XMLs (without `--recursive`, `check` only inspects root `<pack>/Languages/<lang>` and returns `ok: false` if 0 XMLs found).

## LoadFolders Packs (e.g. rjw-zh) — Version Tree Is the Source of Truth

A pack with a root `LoadFolders.xml` loads `1.6/<mod>/...` and `1.7/<mod>/...` content roots per game version and `IfModActive`.

- **Never run `aggregate` on such a pack.** A root `Languages/` copy duplicates every key and is not part of the pipeline. If one exists, `pack-audit` reports it (`root_languages_present`).
- **Same relative path in two co-loaded content roots** (e.g. three `Keyed/SettingsKeys.xml` under `1.6/RJW`, `1.6/privacy-please`, `1.6/rjw-quirks`): only one file wins in game. Fix with `resolve-filename-collisions` (renames to `SettingsKeys__<root-slug>.xml` inside each content root and records `collision_map.json` at the pack root). Never rename by hand.
- **Extraction is unaffected** (English mods keep original names). **Syncing must go through `sync-to-zh-pack`**, which reads `collision_map.json` and the pack's `LoadFolders.xml` to find target folders. Do not run `extract/sync_to_zh_pack.py` with an outdated map.
- Pipeline: `extract` → `sync-to-zh-pack` → `resolve-filename-collisions` (if `pack-audit` shows collisions) → `scan-untranslated` → `apply-tsv` → `check --recursive` + `pack-audit`.
- New mod checklist: add its `<li>` to `LoadFolders.xml` (both `v1.6` and `v1.7` when applicable), then `pack-audit` must show no `missing_on_disk`, no `orphan_lang_trees`, no `same_rel_path_collisions`.
- `conflicting_keys` (same key, different translations across co-loaded roots) are terminology issues: unify the value in every file and record the term with `glossary set`.

| Command | Required args | Optional args | Key JSON fields |
|---|---|---|---|
| `pack-audit` | `--root DIR` | `--language LANG` | `ok`, `load_folders`, `versions[]`, `missing_on_disk[]`, `orphan_lang_trees[]`, `root_languages_present`, `same_rel_path_collisions[]`, `conflicting_keys_count`, `conflicting_keys[]`, `sync_map_drift[]`, `collision_map_issues[]` |
| `resolve-filename-collisions` | `--root DIR` | `--language LANG` `--apply` (omit = dry-run) | `renames[{from,to}]`, `skipped[]`, `map_path` |
| `sync-to-zh-pack` | `--extract-root DIR` `--zh-root DIR` | `--manifest FILE` | `mods[{packageId,status,zh_folder,folder_source,files,kept,filled,new_count}]`, `report_path` |
| `merge-lang-tree` | `--root DIR` `--from REL` `--to REL` | `--language LANG` `--keep-source` `--apply` (omit = dry-run) | `copy_files[]`, `merge_files[]`, `conflict_count`, `conflicts[]` (target Chinese kept), `resolved_aggregated`, `deleted[]` |

Orphan trees: `pack-audit` lists each with `loaded_counterpart`. When it is set, preview `merge-lang-tree --from <content_root> --to <loaded_counterpart>`, report `conflicts` to the user, then `--apply`. When it is `null`, the folder is missing from `LoadFolders.xml`: look up the condition in the source mod's own `LoadFolders.xml` before adding an entry.

## Semantics & Edge Cases

- `aggregate`: only for flat packs without `LoadFolders.xml` (returns a `warning` otherwise). Copies submod `Languages/<lang>/{Keyed,DefInjected}/*.xml` into `<root>/Languages/<lang>/`, auto-numbering collisions (`a.xml`, `a1.xml`). Safe to re-run. Without `--versions`: scans root + all version dirs. With `--versions 1.7`: scans ONLY `1.7/` unless `--include-root`.
- `import-template`: if `--mod-dir` omitted, infers from `--csv` parent.
- `extract`: uses batch defaults (smart data source; `merge` if output exists else `new`). Does NOT generate `LoadFolders.xml`.
- `migrate`: default overwrites existing entries and uses scope mapping. `--only-fill-empty` keeps existing; `--flat` matches by key only.
- `apply-tsv`: `kept_existing` = file already has different Chinese text (hand-edited), never overwritten.

## Mandatory User Confirmations / Reports

1. **Before destructive/overwrite ops** (`extract-batch`, `aggregate --delete-existing`, `import-template --no-merge`): warn user and get confirmation first.
2. **After `aggregate --check` or `check`**:
   - `ok: false` (`parse_errors` or `xml_files == 0`): MUST report.
   - `duplicate_keys_same_value > 0`: mention count briefly.
   - `duplicate_keys_different_value_count > 0`: list keys + differing values and **ask user** whether to unify or keep.
   - If both `<root>/Languages` and version dirs (e.g. `1.7/`) exist in a LoadFolders pack: the root copy is redundant; propose deleting it after a backup.

## Editing XML & Translation Format Red Lines (auto-checked by `apply-tsv`)

- **Placeholders**: keep `{PAWN_nameDef}` in `{}` (TraitDef, Keyed) and `[PAWN_nameDef]` in `[]` (BackstoryDef, RulePackDef, QuestScriptDef) verbatim — NEVER swap `{}` and `[]`; never add or drop `{0}`, `{1}`.
- **Punctuation & tags**: inside `{PAWN_gender ? 他 : 她}` use ASCII `?` and `:`; `<color=#...>` and `</color>` must close in pairs; use `\n` for newlines (never `/n`).
- **RulePack rules**: in `left_key(cond)->right_text` (or `-&gt;` in XML), NEVER translate the left key or parenthesized conditions; translate only meaningful words on the right. Meaningless syllables for random person/deity/ancient names may stay in English.
- **No placeholders/junk**: never output `文本.todo`, `已废弃`, or half-translated mixed English/Chinese sentences.
- **File encoding**: preserve existing UTF-8 BOM and line endings (CRLF/LF).
- **Test suite**: `python -m pytest -q`.
