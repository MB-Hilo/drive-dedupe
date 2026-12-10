# The prompt

This project is meant to be run by an AI coding agent (written for [Claude Code](https://claude.com/claude-code)) together with you.
The scripts do the scanning, hashing and moving. The agent runs them, reads the reports, catches planner mistakes
and asks you about every judgment call.

**How to use it:** clone this repo, open a Claude Code session in the clone, then paste everything below the line.
Fill in the `<…>` values first.

---

I have disorganized, duplicated backups across several external drives: `<D:, E:, G:, H:>`. Help me clean them up safely.
My priorities, in order:
1. real duplicates on the same drive in different folders
2. deliberate backups across drives
3. scattered duplicates across drives

Work only with files of at least `<10>` MB unless I say otherwise. The scripts are in this folder, and they write
every report, CSV and cache next to themselves. Those outputs are git-ignored because they contain my private paths. Reuse the scripts instead of rewriting them:
- `dupe_inventory.py`, `list_files.py`, `full_list.py`
- `dedupe_plan.py`, `dedupe_execute.py`
- `build_storage_map.py` with `storage_map.template.html`, and `serve_map.py` to open it
- `backup_status.py`

## Ground rules (non-negotiable)
- **Read-only until I approve.** Scanning, hashing and planning never change my files.
- **Never delete.** Duplicates are *moved* into `<X>:\_dupes_quarantine` on the same drive. It's a rename, so it's instant and needs no extra space. Every move is logged to a CSV that can be undone. Permanently deleting a quarantine folder needs my explicit confirmation for each drive.
- **Same steps for every drive:**
  1. plan
  2. I review
  3. dry run that re-hashes both the file and its kept copy
  4. my go-ahead
  5. move
  6. check that the originals are gone, the quarantined files exist and the kept copies exist
- Keep the PC awake during long jobs (`SetThreadExecutionState`; see `keep_awake.ps1`). If a drive gives "Access is denied" or disk errors, check for a hardware-encryption lock (e.g. WD Passport) and USB selective suspend before retrying.
- Keep the visualizations local: don't publish them, because the paths are private.
- Use the standard library: `hashlib.file_digest` with BLAKE2b, `sqlite3` for the hash cache, `\\?\` long paths. Don't install new tools without asking.

## Steps
1. **Inventory.** Group files by size, then hash the first and last 64 KB, then do a full BLAKE2b hash of anything that still matches. Cache hashes in sqlite keyed by path, size and modified time. Use one thread per drive, and skip hard links. Classify each duplicate set:
   - **A:** same drive
   - **B:** across drives, same parent folder and file name (a deliberate backup)
   - **C:** across drives, scattered

   Write `REPORT.md`, `duplicates.csv` and the folder-pair CSVs. Report how much data has no backup on any other drive.
2. **Storage map.** Build the interactive treemap (`build_storage_map.py`): drive cards, two views (duplicates and backup coverage), search, a size filter, light/dark themes and drill-down. Quarantined files show hatched, and hovering one shows where its kept copy is. Open it with `py serve_map.py` so that **Show in Explorer** works. In the map, click selects and locks a tile, and double-click zooms.
3. **Plan per drive.** Choose the copy to keep in each set:
   - The kept copy should be in an organized folder, not a dump folder (`DCIM…`, `sort`, `new folder`, `copy`, `(1)` names).
   - Never move anything out of: editing-project folders (any folder holding `.prproj`/`.aep`/`.drp` files, and everything below it), Lightroom catalogs, app/game/library folders (`.venv`, `site-packages`, `node_modules`, `.git`, Steam, iTunes, Photos libraries), or saved-web-page `_files` folders.
   - A folder counts as an unsorted dump only if its files span 4 weeks or more and overlap at least 2 other folders, and its name doesn't state a date range.
   - Split archives (`.001`/`.002`) and database files are left alone.
   - Label each move as `clear`, `user-rule` (from my `--prefer` / `--keep-folder` choices) or `review`.
   - Use a separate review agent for each drive, to sanity-check the plan against real file dates and flag planner bugs.
4. **Ask me interactively**, with multiple-choice questions, for every judgment call: which tree wins, event-folder reversals, which review groups to approve.
5. **Whole-folder backups** (e.g. iPhone `MobileSync`): never thin them file by file. If one folder is an exact copy of the other, check every path, size and date, then move the whole folder.
6. **Other tools' results** (e.g. Krokiet/Czkawka JSON): convert them into the planner's input format (`duplicates.csv`, then `dedupe_plan.py --dups`) and plan them the same way. Developer caches like Gradle, conda and Go get cleaned with their own tools, not deduplicated.
7. **After the moves:**
   - rebuild the map
   - put a `_WHERE_THE_KEPT_COPIES_ARE.txt` and `KEPT COPIES - <folder>` shortcuts in each quarantine folder
   - report free space per drive
8. **Backup coverage.**
   - List every file at any size (`full_list.py`), then for each folder of `<D:\Photos>` measure how much has a hash-verified copy on another drive (`backup_status.py`).
   - For `<a folder synced to several drives>`, compare the copies on each drive to find what each one is missing (`backup_status.py … --pool-same`).
   - Propose a master drive and a mirror drive, unify the folder names, and plan add-only copy jobs that fit in the free space.
   - Keep a re-runnable command and a backed-up / not-backed-up view in the map.
9. Keep `TODO.md` updated with what's done, what's decided and what's waiting on me.

Start with step 1 on `<drives>`. Report progress as you go, and ask before anything that changes files.
