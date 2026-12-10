# Instructions for AI agents working in this repo

This repo cleans up duplicated backups on someone's drives, which may hold their only copy of their photos. These rules always apply:

1. **Read-only until the user approves.** `dupe_inventory.py`, `list_files.py`, `full_list.py`, `dedupe_plan.py`,
   `backup_status.py`, `build_storage_map.py` and `dedupe_execute.py … verify` never change the user's files: run them freely.
   `dedupe_execute.py … execute` and `… undo` move files: ask first, for each drive, and only after a `verify` run.
2. **Never delete the user's files.** Duplicates are moved into `X:\_dupes_quarantine` on the same drive. Permanently deleting a
   quarantine folder needs the user's explicit confirmation for that drive.
3. **Reuse the scripts.** Don't rewrite them. Read each script's docstring for its options. Standard library only: ask before installing anything.
4. **Keep output private.** Scripts write CSVs, `hash_cache.sqlite`, logs, plans and `storage_map.html` into this folder. They
   contain real paths and are git-ignored. Never commit, upload or publish them, and check `git status` before any commit.
5. **Ask, don't guess.** For any judgment call (which copy or folder tree to keep, review-labelled groups), ask the user a
   multiple-choice question.

Scans and hashing can take hours. Run them in the background. When output isn't a terminal, they print a timestamped line
every 30 s with the percentage, speed and ETA (`PROGRESS_EVERY=<seconds>` changes the interval). Read the latest line to report
progress, and don't poll more often than that.

The full step-by-step workflow is in [`PROMPT.md`](PROMPT.md). To show the user the map with working "Show in Explorer"
buttons, run `py serve_map.py`.
