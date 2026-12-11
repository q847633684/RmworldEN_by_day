---
name: rimworld-translate-chunk
description: >-
  Translate one untranslated chunk (todo_NN.tsv) of a RimWorld mod pack using
  hints, write zh_NN.tsv, then dry-run, lint-fix and apply via cli.py. Use when
  the user asks to translate untranslated entries, todo chunks, zh_NN.tsv, or
  Vanilla-Expanded-ZH remaining English strings.
---

# Translate One Chunk (todo_NN.tsv → zh_NN.tsv)

Work dir example: `work/vanilla_zh/`. Pack root example: `C:/Program Files (x86)/Steam/steamapps/common/RimWorld/Mods/Vanilla-Expanded-ZH`.
All commands run from `C:/Users/21061/Desktop/RmworldEN_by_day`, PowerShell (`;` not `&&`).

## Steps

1. **Scan once** (skip if `all.json` exists): `python cli.py scan-untranslated --root "<pack>" --out-dir "<work>" --json`
2. **Read input**: `<work>/todo_NN.tsv` (`idx<TAB>tag<TAB>en`) and `<work>/hints_NN.json` (`custom` = user-confirmed terms, MUST follow; `official` = reference).
3. **Write output**: `<work>/zh_NN.tsv` with `idx<TAB>tag<TAB>zh`, same rows, same order, same count.
   - Never change `idx` or `tag`. A wrong tag blocks the whole write (`TSV_TAG_MISMATCH`).
   - Keep placeholders verbatim: `{PAWN_nameDef}` stays in `{}`, `[PAWN_nameDef]` in `[]`, `{0}` `{1}` unchanged in count.
   - Inside `{...}` conditions use ASCII `?` and `:`.
   - `<color=#...>...</color>` must be paired; newlines are `\n` (never `/n`).
   - RulePack lines (`left->right`, XML `-&gt;`): do not translate the left key or `(conditions)`; translate only right-side words.
   - Proper names with no meaning (random syllables) may stay identical to English (identity is skipped safely).
   - Never output `文本.todo`, `已废弃`, or half-translated mixed sentences.
   - A term in `hints.custom` must use its `chinese` value exactly (use `/`-separated alternatives only if the entry lists them).
4. **Dry-run**: `python cli.py apply-tsv --work-dir "<work>" --root "<pack>" --strict --report "<work>/report_NN.md" --json`
   - Need `ok: true`, `mismatch_count: 0`, `lint_error_count: 0`.
   - Otherwise read `lint_errors[]` / `mismatches[]`, fix the exact `idx`, rerun.
5. **Glossary audit on the work dir**: `python cli.py glossary audit --work-dir "<work>" --json` → fix every `work_violations` entry (`TERM_NOT_USED` / `FORBIDDEN_TERM_USED`) before applying.
6. **Apply**: `python cli.py apply-tsv --work-dir "<work>" --root "<pack>" --strict --apply --report "<work>/report_applied.md" --json`
7. **Verify**: `python cli.py check --root "<pack>" --recursive --json` → `ok: true`.

## Rules

- Do not apply if any step reports blocked/failed; never bypass `--strict`.
- To undo: `python cli.py restore --work-dir "<work>" --root "<pack>" --apply --json` (restores latest backup; preview without `--apply` first).
- Report to the user: number changed, number kept (`kept_existing`, hand-edited, not overwritten), and the report path.
- If you need a term decision you cannot make from `hints`, ask the user, then record it with `glossary set`.
