---
name: rimworld-pack-verify
description: >-
  Acceptance checklist after editing or applying RimWorld translations: XML
  validity, duplicate keys, version-tree coverage, glossary audit, test suite,
  backups, and in-game duplicate-load risks. Use after apply-tsv, import,
  migrate, cleanup, pack-audit/resolve/merge, or any manual XML edit in a
  translation pack, or when the user asks whether the pack is ready / 验收 / 检查.
---

# Pack Verification (run after any write)

Run from `C:/Users/21061/Desktop/RmworldEN_by_day`, PowerShell.
Replace `<pack>` with the translation pack root.

## Checklist (in order, stop on first hard failure)

1. **Environment**: `python cli.py doctor --json`
   - `ok: false` → fix the `fail` items first.
2. **XML validity across all version trees**: `python cli.py check --root "<pack>" --recursive --json`
   - `ok: false` with `parse_errors` → report file + error; fix or restore.
   - `xml_files: 0` with `warning` → wrong root or need `--recursive` for version trees; say so, do not claim success.
3. **Duplicate keys** (same report): `duplicate_keys_different_value_count > 0` → list keys and differing values, ask the user which to keep. `duplicate_keys_same_value` → mention count only.
4. **Pack structure** (packs with a root `LoadFolders.xml`, e.g. rjw-zh): `python cli.py pack-audit --root "<pack>" --json`
   - `missing_on_disk` → LoadFolders points to a folder that does not exist.
   - `orphan_lang_trees` → translations that are never loaded (merge their keys into a loaded path, then delete).
   - `root_languages_present: true` → redundant root `Languages/` copy; propose deletion after backup.
   - `same_rel_path_collisions` → run `resolve-filename-collisions` (dry-run first).
   - `conflicting_keys` → same key translated differently across co-loaded roots; list them and unify.
5. **Terminology**: `python cli.py glossary audit --json` → report `self_forbidden_count > 0` as a glossary bug to fix with `glossary set`.
6. **Test suite** (only when the repo code changed): `python -m pytest -q` → all passed.
7. **Backups exist** for any write: check `backup_dir` from the apply output; mention how to undo (`cli.py restore --apply`).
8. **In-game check**: ask the user to load the game and look for duplicate-load or missing-def warnings from the pack.

## Reporting format

- One line per step: `pass` / `fail` / `skipped (reason)`.
- Quote exact file names and keys for every failure.
- Do not say the pack is "done" unless steps 1–4 pass and the user has confirmed the in-game result.

## Things not to do

- Do not run `extract-batch` as part of verification (it overwrites user work). Only with explicit confirmation.
- Do not create a root `Languages/` copy on LoadFolders packs.
- Do not use `main.py`.
