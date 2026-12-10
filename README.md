# drive-dedupe

Clean up duplicated, disorganized backups spread across several external drives safely, with an AI agent doing
the legwork and you making the decisions.

- **Finds duplicates** across drives by content (BLAKE2b), fast: group by size, then hash the first and last 64 KB, then a full hash, all cached in sqlite.
- **Plans which copy to keep** with rules that keep files in organized folders over camera dumps and `(1)` copies, and never pulls media out of editing projects, Lightroom catalogs or app folders.
- **Never deletes.** Duplicates are *moved* to `X:\_dupes_quarantine` on the same drive (an instant rename). Every move is logged and can be undone.
- **Interactive storage map:** a single-file HTML treemap of every drive with duplicate and backup-coverage views, search, a size filter, dark mode and drill-down.
- **Backup coverage:** for any folder, how much has a verified copy on another drive, and what each synced copy is missing.

**[Try the map with demo data →](docs/demo.html)** (download it and open it in a browser; it's made-up data)

## How it works

The workflow lives in [`PROMPT.md`](PROMPT.md). Paste it into a [Claude Code](https://claude.com/claude-code) session
opened in this folder. The agent then runs the scripts, reviews the plans, and asks you a multiple-choice question for every
judgment call. You can also run the scripts by hand, from this folder:

| Step | Script | Changes files? |
|---|---|---|
| Inventory duplicates (≥ N MB) | `py dupe_inventory.py . DEGH 10` → `REPORT.md`, `duplicates.csv`, folder-pair CSVs | no |
| List files for the map | `py list_files.py files_10mb.csv DEGH 10` → `files_10mb.csv` | no |
| Plan one drive | `py dedupe_plan.py E [--prefer E:\Photos\Sorted]` → `DEDUPE_PLAN_E.md`, `dedupe_plan_E.csv` | no |
| Dry run (re-hashes both copies) | `py dedupe_execute.py E verify` → `dedupe_verified_E.csv` | no |
| Move to quarantine | `py dedupe_execute.py E execute` → `dedupe_moves_E_<time>.csv` | **moves** (same drive) |
| Undo | `py dedupe_execute.py E undo dedupe_moves_E_<time>.csv` | moves back |
| Storage map | `py build_storage_map.py` → `storage_map.html` | no |
| Every file, any size | `py full_list.py files_all.csv DEGH` → `files_all.csv` | no |
| Backup coverage | `py backup_status.py photos D:\Photos` | no |
| Keep PC awake during a job | `powershell -File keep_awake.ps1 -ProcessId <pid>` | no |

Each script's docstring has the full options.

## Requirements

- Windows (volume labels, `\\?\` long paths and `SetThreadExecutionState` use Win32 calls)
- Python 3.11+ (`hashlib.file_digest`). Standard library only, no `pip install`.

## Privacy

Everything the scripts write (CSVs, `hash_cache.sqlite`, logs, plans, `storage_map.html`) contains your real file
paths. It lands in this folder and is excluded by `.gitignore`. Check `git status` before you commit, and don't publish
your own map.

## Building on it

- **New visualizations:** the map is `storage_map.template.html` plus one JSON blob. Its format is in
  [`docs/DATA_FORMAT.md`](docs/DATA_FORMAT.md), and `examples/make_demo.py` shows how to produce it without scanning a drive.
- **Planner rules** (dump-folder patterns, protected folders, app folders) are regexes at the top of `dedupe_plan.py`.
- **Other dedupe tools:** convert their output into `duplicates.csv` columns and pass it with `dedupe_plan.py --dups`.
- macOS/Linux support would mean replacing the Win32 calls; contributions welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. The vendored [d3-hierarchy](https://github.com/d3/d3-hierarchy) is ISC-licensed (`vendor/LICENSE-d3-hierarchy`).
