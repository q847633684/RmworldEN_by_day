---
name: rimworld-zh-tool
description: >-
  Operate the user's Day Translation RimWorld localization tool
  (RmworldEN_by_day) via cli.py to extract translations, import CSVs, migrate
  old translations, clean outdated keys, resolve DefInjected, check XML, and
  aggregate ChineseSimplified XML files to a mod pack root. Use when the user
  mentions their RimWorld translation tool, RmworldEN_by_day, extracting/importing
  RimWorld mod translations, or aggregating/checking Chinese translations.
---

# RmworldEN_by_day (AI Quick Reference)

- **CWD**: `C:/Users/21061/Desktop/RmworldEN_by_day`
- **Entrypoint**: `python cli.py <COMMAND> ... --json`
- **Never run**: `main.py` or interactive `handle_*` functions (they call `input()`).
- **Contract**: `--json` writes ONLY JSON to `stdout` (logs go to `stderr`). Exit codes: `0`=ok, `1`=business/check error, `2`=arg error.
- **Shell**: PowerShell on Windows — chain commands with `;`, never `&&`.

## Commands

| Command | Required args | Optional args | Key JSON fields (`ok: bool`) |
|---|---|---|---|
| `aggregate` | `--root DIR` | `--versions VER ...` `--include-root` `--language LANG` `--delete-existing` `--check` | `keyed_files`, `definjected_files`, `check{ok,xml_files,parse_errors,duplicate_keys_same_value,duplicate_keys_different_value_count,duplicate_keys_different_value}` |
| `check` | `--root DIR` | `--language LANG` | `xml_files`, `parse_errors[]`, `duplicate_keys_same_value`, `duplicate_keys_different_value_count`, `duplicate_keys_different_value[]` |
| `import-csv` | `--root DIR` `--csv FILE` | `--language LANG` | `success`, `total`, `failed[]` |
| `import-template` | `--csv FILE` | `--mod-dir DIR` `--language LANG` `--no-merge` | `csv`, `mod_dir`, `language` |
| `extract-batch` | `--workshop DIR` `--version VER` `--output DIR` | `--workers 1-8` (default 4) | `found`, `success`, `failed[{mod,mod_dir,reason}]`, `output_dir` |
| `extract` | `--mod-dir DIR` `--output DIR` | `--version VER` | `mod_dir`, `output_dir`, `csv_path` |
| `migrate` | `--old-dirs DIR ...` `--new-dir DIR` | `--language LANG` `--only-fill-empty` `--flat` | `updated_files` |
| `cleanup-keys` | `--root DIR` | `--language LANG` | `deleted_entries`, `modified_files` |
| `resolve-definjected` | `--root DIR` | — | `dirs`, `migrated_keys`, `updated_files`, `deleted_agg` |
| `scan-untranslated` | `--root DIR` (pack root), `--out-dir DIR` (new dir) | `--chunk-size 250`, `--force`, `--include-root`, `--language L` | `untranslated_total`, `todo_files[]`, `parse_errors` |
| `apply-tsv` | `--work-dir DIR` (= out-dir), `--root DIR` (= pack root) | `--apply` (omit = dry-run) | `mode`, `stats{changed,identity,already_applied,kept_existing,no_translation,mismatch}`, `mismatches[]`, `backup_dir` |

## Glossary (Terminology) — ALWAYS consult before translating

| Action | Command |
|---|---|
| Search (custom first, then base dicts) | `python cli.py glossary search --query "<英文或中文>" [--exact] --json` |
| Add or correct (same English overwrites) | `python cli.py glossary set --en "<EN>" --zh "<ZH>" [--context C] [--note N] --json` |
| Delete | `python cli.py glossary delete --en "<EN>" --json` |
| Batch import TSV (`english<TAB>chinese[<TAB>context[<TAB>note]]`) | `python cli.py glossary import --tsv <file> --json` |

Rules:
- Custom table `user_config/config/custom_glossary.yaml` has highest priority. Base dicts (`official_game_terms`, `general_dictionary`, `adult_dictionary`, `artist_dictionary`) are known to contain wrong or context-free entries (e.g. `Pawn` → `典当`); never trust them blindly.
- When the user corrects a translation or confirms a term, immediately run `glossary set` (no need to ask). `set` output `overrides_base` shows which base entries it supersedes.
- Use `--exact` for term lookup; without it, substrings are matched.

## Translate Untranslated Entries (AI Workflow)

1. `python cli.py scan-untranslated --root "<pack>" --out-dir "<work>" --json` → read `todo_files`.
2. For each `todo_NN.tsv` (columns: `idx<TAB>tag<TAB>en`), search key terms with `glossary search` first, then write `zh_NN.tsv` with columns `idx<TAB>tag<TAB>zh`, same rows and order. Never change `idx` or `tag`. Keep `[placeholders]`, `{0}` and `-&gt;` template syntax verbatim; translate only the words. Write the same text as `en` if it is a proper name (identity is skipped safely).
3. `python cli.py apply-tsv --work-dir "<work>" --root "<pack>" --json` (dry-run). Require `ok: true` and `mismatch_count: 0`; otherwise investigate `mismatches`.
4. `python cli.py apply-tsv --work-dir "<work>" --root "<pack>" --apply --json`. Originals are backed up to `<work>/backup/<timestamp>/`.
5. `python cli.py check --root "<pack>" --json` to verify XML.

Semantics: `kept_existing` = file already holds a different Chinese translation (likely hand-edited); it is never overwritten. Scan only covers version-tree sources; root `Languages/` copies are skipped unless `--include-root`.

## Semantics & Edge Cases

- `aggregate`: copies all submod `Languages/<lang>/{Keyed,DefInjected}/*.xml` into `<root>/Languages/<lang>/`, auto-numbering collisions (`a.xml`, `a1.xml`). Safe to re-run (skips output dir itself). Without `--versions`: scans root + all version dirs. With `--versions 1.7`: scans ONLY `1.7/` unless `--include-root` is also passed.
- `import-template`: if `--mod-dir` omitted, infers from `--csv` parent (strips `Languages/<lang>` if CSV is inside it).
- `extract`: uses batch defaults (smart data source; `merge` if output exists else `new`). Does NOT generate `LoadFolders.xml`.
- `migrate`: default overwrites existing entries and uses scope mapping. Pass `--only-fill-empty` to keep existing; `--flat` to match by key only.

## Mandatory User Confirmations / Reports

1. **Before destructive/overwrite ops** (`extract-batch`, `aggregate --delete-existing`, `import-template --no-merge`): warn user and get confirmation first.
2. **After `aggregate --check` or `check`**:
   - `parse_errors` non-empty (`ok: false`): MUST report file + error.
   - `duplicate_keys_same_value > 0`: mention count briefly.
   - `duplicate_keys_different_value_count > 0`: list keys + differing values and **ask user** whether to unify or keep.
   - If both `<root>/Languages` and version dirs (e.g. `1.7/`) exist: remind user to watch for duplicate load warnings in-game.

## Editing XML & Translation Format Red Lines

- **Placeholders**: keep `{PAWN_nameDef}` in curly braces (TraitDef, Keyed) and `[PAWN_nameDef]` in square brackets (BackstoryDef, RulePackDef, QuestScriptDef) verbatim — NEVER swap `{}` and `[]`; never add or drop `{0}`, `{1}`.
- **Punctuation & tags**: inside `{PAWN_gender ? 他 : 她}` use ASCII `?` and `:`; `<color=#...>` and `</color>` must close in pairs; use `\n` for newlines (never `/n`).
- **RulePack rules**: in `left_key(cond)->right_text` (or `-&gt;` in XML), NEVER translate the left key or parenthesized conditions; translate only meaningful words on the right. Meaningless syllables for random person/deity/ancient names may stay in English.
- **No placeholders/junk**: never output `文本.todo`, `已废弃`, or half-translated mixed English/Chinese sentences.
- **File encoding**: preserve existing UTF-8 BOM and line endings (CRLF/LF).
- **Verify after edits**: `python cli.py check --root "<pack_root>" --json`.
- **Test suite**: `python -m pytest -q`.
