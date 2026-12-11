---
name: rimworld-glossary-curation
description: >-
  Maintain the RimWorld translation terminology: add or correct terms in the
  custom glossary, batch import TSV, search base dictionaries, detect conflicts
  with official/general dictionaries, and audit translations for term
  consistency. Use when the user corrects a translation, confirms a term,
  mentions a term should be unified, or asks about glossary/术语/译名.
---

# Glossary Curation (cli.py glossary)

Custom table (highest priority, edit through CLI only): `user_config/config/custom_glossary.yaml`.
Base dictionaries (read-only, known to contain wrong or context-free entries): `official_game_terms`, `general_dictionary`, `adult_dictionary`, `artist_dictionary`.
Run from `C:/Users/21061/Desktop/RmworldEN_by_day`, PowerShell.

## Commands

```
python cli.py glossary search --query "<text>" [--exact] --json
python cli.py glossary search --queries "Pawn" "Shuttle" --exact --json
python cli.py glossary search --from-tsv "<work>/todo_00.tsv" --json
python cli.py glossary set --en "<EN>" --zh "<ZH>" [--context "<ctx>"] [--note "<note>"] --json
python cli.py glossary import --tsv "<file.tsv>" --json
python cli.py glossary delete --en "<EN>" --json
python cli.py glossary audit --json
python cli.py glossary audit --work-dir "<work>" --json
```

## Procedure

1. **Before translating** a chunk: `glossary search --from-tsv <todo_NN.tsv>` (or rely on `hints_NN.json`).
2. **When the user corrects or confirms a translation**: immediately run `glossary set` (do not ask again). Put the reason in `--note`, e.g. `禁用：航天飞机、班车`.
3. **Read `overrides_base`** in the `set` output. It lists base-dictionary translations the new entry overrides. Mention them to the user only if they look like real alternatives.
4. **Batch changes** (many terms at once): write a TSV `english<TAB>chinese<TAB>context<TAB>note` and run `glossary import`.
5. **Consistency check**: `glossary audit` lists:
   - `custom_vs_base`: custom term differs from base dictionary (informational; custom wins).
   - `self_forbidden`: a custom term's own Chinese contains a word its note forbids (must fix that entry with `glossary set`).
   - With `--work-dir`: `TERM_NOT_USED` (translation ignores the mandated term) and `FORBIDDEN_TERM_USED` (translation uses a forbidden word). Fix these in `zh_NN.tsv`.
6. **Deleting**: only when the user asks. `glossary delete` removes the custom entry only; base entries are never edited by the tool.

## Notes

- Matching: `search` without `--exact` matches substrings in English or Chinese. Use `--exact` to find the canonical entry.
- Keep one canonical Chinese per English term in the custom table. Use `" / "` in `chinese` only for genuinely equal alternatives (the audit accepts any of them).
- Never hand-edit `custom_glossary.yaml`; use the CLI so the file stays valid and the SQLite cache is refreshed automatically.
