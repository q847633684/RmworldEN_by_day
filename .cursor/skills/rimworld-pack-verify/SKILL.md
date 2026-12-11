---
name: rimworld-pack-verify
description: >-
  Acceptance checklist after editing or applying RimWorld translations: XML
  validity, duplicate keys, version-tree coverage, glossary audit, test suite,
  backups, and in-game duplicate-load risks. Use after apply-tsv, aggregate,
  import, migrate, cleanup, or any manual XML edit in a translation pack, or
  when the user asks whether the pack is ready / 验收 / 检查.
---

# Pack Verification (run after any write)

Run from `C:/Users/21061/Desktop/RmworldEN_by_day`, PowerShell.
Replace `<pack>` with the translation pack root.

## Checklist (in order, stop on first hard failure)

1. **Environment**: `python cli.py doctor --json`
   - `ok: false` → fix the `fail` items first.
2. **XML validity across all version trees**: `python cli.py check --root "<pack>" --recursive --json`
   - `ok: false` with `parse_errors` → report file + error; fix or restore.
   - `xml_files: 0` with `warning` → wrong root or not yet aggregated; say so, do not claim success.
3. **Duplicate keys** (same report): `duplicate_keys_different_value_count > 0` → list keys and differing values, ask the user which to keep. `duplicate_keys_same_value` → mention count only.
4. **Terminology**: `python cli.py glossary audit --json` → report `self_forbidden_count > 0` as a glossary bug to fix with `glossary set`.
5. **Test suite** (only when the repo code changed): `python -m pytest -q` → all passed.
6. **Backups exist** for any write: check `backup_dir` from the apply output; mention how to undo (`cli.py restore --apply`).
7. **In-game risk note** (always mention when `<pack>/Languages` and version folders both have the same language files): duplicated loading can make RimWorld ignore or warn on files; ask the user to check the game log after loading.

## Reporting format

- One line per step: `pass` / `fail` / `skipped (reason)`.
- Quote exact file names and keys for every failure.
- Do not say the pack is "done" unless steps 1–3 pass and the user has confirmed the in-game result.

## Things not to do

- Do not run `aggregate --delete-existing` or `extract-batch` as part of verification (they overwrite user work). Only with explicit confirmation.
- Do not use `main.py`.
