"""Plan same-drive de-duplication for ONE drive. READ-ONLY: it never moves, renames or deletes anything.

Inputs (same folder): duplicates.csv (from dupe_inventory.py)
Outputs: dedupe_plan_<D>.csv (one row per file to quarantine) and DEDUPE_PLAN_<D>.md (summary for review)

For every set of identical files on the drive, exactly one copy is KEPT, chosen by the rules below;
the others are planned to move to <D>:\\_dupes_quarantine\\<original path>. Sets where a copy would have to
come out of a protected folder (video-editing projects) are left alone entirely.

Usage: py dedupe_plan.py E [--prefer E:\\Photos\\Sorted ...] [--keep-folder D:\\Projects\\Final ...]
  --keep-folder FOLDER: like --prefer but only files directly in FOLDER, not its subfolders.
  --prefer FOLDER: user rule. If a set has a copy under FOLDER, a copy there is always kept;
  copies outside it are planned with confidence 'user-rule'.
"""
import csv, os, re, sys, time
from collections import defaultdict

S = os.path.dirname(os.path.abspath(__file__))
DRIVE = sys.argv[1].upper()[0]
PREFER, KEEP_DIRS, EXTRA_PROTECT = [], [], []
DUPS = os.path.join(S, 'duplicates.csv')  # --prefer FOLDER (folder and its subfolders), --keep-folder FOLDER (that folder only)
for flag, val in zip(sys.argv[2::2], sys.argv[3::2]):
    if flag == '--prefer':
        PREFER.append(val.rstrip('\\').lower() + '\\')
    elif flag == '--dups':
        DUPS = val
    elif flag == '--protect':
        EXTRA_PROTECT.append(val.rstrip('\\').lower())
    elif flag == '--keep-folder':
        KEEP_DIRS.append(val.rstrip('\\').lower())
    else:
        sys.exit(f'unknown option {flag}')
in_keepdir = lambda p: os.path.dirname(p).lower() in KEEP_DIRS
in_pref = lambda p: in_keepdir(p) or any(p.lower().startswith(x) for x in PREFER)
RULES = ', '.join([x + '*' for x in PREFER] + KEEP_DIRS)
QUAR = f'{DRIVE}:\\_dupes_quarantine'

# Folders that are copies/staging areas rather than the organised home of a file (lower = move first)
DUMP_DIR = re.compile(r'^(\d{3}[A-Z_]{5}|[a-z]*\d{3}(MSDCF|CANON|APPLE|GOPRO|MEDIA|NIKON|OLYMP|_FUJI|_PANA))$', re.I)
STAGING = re.compile(r'^(dcim\w*|sort|to sort|sort for backup|double check|temp|tmp|new folder|unsorted|import|imports|'
                     r'misc|backup|backups|old|older|copy|copies|dcim|download|downloads|desktop)$', re.I)
COPY_NAME = re.compile(r'(\s?\(\d{1,2}\)|\s-\s?copy(\s?\(\d{1,2}\))?|[_ ]copy\d*)(\.[^.]+)?$', re.I)
YEAR = re.compile(r'(^|\D)(19[89]\d|20[0-3]\d)(\D|$)')
# Never take files OUT of these: editing software refers to media by path
PROTECTED = re.compile(r'(video editing|premiere|after effects|davinci|resolve|final cut|hd movie maker|'
                       r'encoded files|auto-save|preview files|\.prproj|lightroom catalog|\.lrdata)', re.I)


def parts(p):
    return p.split('\\')[1:]


APP_DIR = re.compile(r'^(steam|steamlibrary|steamapps|program files( \(x86\))?|programdata|windowsapps|xboxgames|'
                     r'epic games|gog galaxy|gog games|riot games|battle\.net|ea games|origin games|ubisoft|'
                     r'ubisoft game launcher|oculus|daybreak game company|installed games|appdata|node_modules|\.git|'
                     r'\.venv|venv|site-packages|__pycache__|comfyui|itunes|itunes media|.*\.photoslibrary|'
                     r'.*\.migratedphotolibrary|.*\.photolibrary|.*_files)$', re.I)  # _files = saved web page assets


PROJECT_EXT = ('.prproj', '.aep', '.aepx', '.drp', '.veg', '.kdenlive', '.wlmp', '.mlt', '.camproj', '.tscproj',
               '.vpj', '.prel', '.fcpbundle', '.imovieproj', '.sesx', '.als', '.flp', '.psd')


def find_project_dirs(drive):
    """Folders on the drive that contain an editing-project file (cached in project_dirs_<D>.txt)."""
    cache = os.path.join(S, f'project_dirs_{drive}.txt')
    if os.path.exists(cache) and time.time() - os.path.getmtime(cache) < 7 * 86400:
        return [l.strip() for l in open(cache, encoding='utf-8') if l.strip()]
    found = set()
    for dp, dns, fns in os.walk('\\\\?\\' + drive + ':\\'):
        dns[:] = [d for d in dns if d.lower() not in ('$recycle.bin', 'system volume information', '_dupes_quarantine')]
        if any(f.lower().endswith(PROJECT_EXT) and not f.lower().endswith('.psd') for f in fns):
            found.add(dp[4:].lower())
    with open(cache, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(sorted(found)))
    return sorted(found)


PROJECT_DIRS = find_project_dirs(DRIVE) + EXTRA_PROTECT


def in_project(p):
    d = os.path.dirname(p).lower()
    return any(d == x or d.startswith(x + '\\') for x in PROJECT_DIRS)


def is_protected(p):
    return in_project(p) or any(PROTECTED.search(x) or APP_DIR.match(x) for x in parts(p)[:-1])


def score(p):
    """Higher = better place to keep the file. Returns (score, reasons)."""
    s, why = 0, []
    dirs, name = parts(p)[:-1], parts(p)[-1]
    if any(DUMP_DIR.match(d) for d in dirs):
        s -= 50; why.append('camera dump folder')
    if any(STAGING.match(d) for d in dirs):
        s -= 30; why.append('staging/backup folder')
    if COPY_NAME.search(name):
        s -= 20; why.append('copy-style filename')
    if any(COPY_NAME.search(d) for d in dirs):
        s -= 25; why.append('copy-style folder name')
    if not os.path.splitext(name)[1]:
        s -= 15; why.append('no file extension')
    folder = os.path.dirname(p)
    if OVERLAPS and dumpish(folder):
        s -= 40; why.append(f'unsorted dump: files span {span_days(folder) / 7:.0f} weeks and overlap '
                            f'{len(OVERLAPS[folder.lower()])} other folders')
    if any(YEAR.search(d) for d in dirs):
        s += 10
    if is_protected(p):
        s += 100  # protected copies are always the keeper
    return s, why


def fmt(n):
    n = float(n)
    for u in ('B', 'KB', 'MB', 'GB'):
        if n < 1024:
            return f'{n:.1f} {u}'
        n /= 1024
    return f'{n:.2f} TB'


FOLDER_FILES = defaultdict(int)  # folder -> number of files >= 10 MB in it (from files_10mb.csv)
FOLDER_PATHS = defaultdict(list)
with open(os.path.join(S, 'files_10mb.csv'), encoding='utf-8', newline='') as fh:
    for r in csv.DictReader(fh):
        if r['path'][0] == DRIVE:
            FOLDER_FILES[os.path.dirname(r['path']).lower()] += 1
            FOLDER_PATHS[os.path.dirname(r['path']).lower()].append(r['path'])

# "Unsorted dump" rule: a folder whose files span >= DUMP_DAYS (by modified date, which camera files keep when
# copied) AND whose duplicates live in >= 2 other folders on this drive looks like a card/phone dump that was
# never organised. Its copies lose to the organised folders.
DUMP_DAYS = 28
OVERLAPS = defaultdict(set)  # folder -> other folders holding copies of its files (filled after grouping)
_span = {}


def span_days(folder):
    f = folder.lower()
    if f not in _span:
        ts = []
        for q in FOLDER_PATHS.get(f, []):
            try:
                ts.append(os.stat('\\\\?\\' + q).st_mtime)
            except OSError:
                pass
        _span[f] = (max(ts) - min(ts)) / 86400 if len(ts) > 1 else 0
    return _span[f]


MONTH = r'(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*'
DATE_RANGE = re.compile(r'(\d{4}[-_.]\d{1,2}([-_.]\d{1,2})?\s*(to|-|–)\s*\d{4}[-_.]\d{1,2})|'
                        rf'({MONTH}(\s+\d{{1,2}})?\s*(to|-|–)\s*{MONTH})|(\d{{1,2}}\s*(to|-|–)\s*\d{{1,2}}(st|nd|rd|th)?\s)', re.I)


def dumpish(folder):
    if any(DATE_RANGE.search(x) for x in folder.split('\\')):
        return False  # e.g. "2013-09-03 to 2013-12-14 ... Japan trip": a long event, not a dump
    return len(OVERLAPS[folder.lower()]) >= 2 and span_days(folder) >= DUMP_DAYS
nfiles = lambda p: FOLDER_FILES[os.path.dirname(p).lower()]


def keep_key(p):
    """Sort key, best keeper first: user rule > folder-name rules > has an extension > not a copy-style name >
    folder holding more of the set (the complete event, not a date import or subset) > deeper > more descriptive name."""
    name = os.path.basename(p)
    return (not in_keepdir(p), not in_pref(p), -score(p)[0], not os.path.splitext(name)[1], bool(COPY_NAME.search(name)),
            -nfiles(p), -len(parts(p)), -len(os.path.splitext(name)[0]), p.lower())


groups = defaultdict(list)
with open(DUPS, encoding='utf-8-sig', newline='') as fh:
    for r in csv.DictReader(fh):
        if r['drive'] == DRIVE:
            groups[(r['group'], r['hash'], int(r['size_bytes']))].append(os.path.join(r['folder'], r['filename']))

for paths in groups.values():
    dirs = {os.path.dirname(p).lower() for p in paths}
    for d in dirs:
        OVERLAPS[d] |= dirs - {d}

plan, skipped_protected, stale = [], [], 0
for (gid, h, size), paths in groups.items():
    if len(paths) < 2:
        continue
    live = []
    for p in paths:  # the file must still exist with the scanned size
        try:
            if os.path.getsize('\\\\?\\' + p) == size:
                live.append(p)
            else:
                stale += 1
        except OSError:
            stale += 1
    if len(live) < 2:
        continue
    # Copies inside project folders are never moved. Outside them, keep the best-organised copy too,
    # so organised folders never lose a file just because a project also uses it.
    free = [p for p in live if not is_protected(p)]
    if len(free) < len(live):
        skipped_protected.append((size, live))  # reported, partially handled below
    if len(free) < 2:
        continue
    # user preference first, then the organisation score
    ranked = sorted(free, key=keep_key)
    keep, movers = ranked[0], ranked[1:]
    keep_flags = score(keep)[1]
    for m in movers:
        flags = score(m)[1]
        # clear = the copy being moved sits in a dump/staging/copy location and the kept copy does not
        conf = 'clear' if flags and not keep_flags else 'review'
        if (in_keepdir(keep) and not in_keepdir(m)) or (in_pref(keep) and not in_pref(m)):
            conf = 'user-rule'
            flags = ['your rule keeps the copy in ' + os.path.dirname(keep)] + flags
        if flags:
            why = flags
        elif nfiles(keep) != nfiles(m):
            why = [f'both locations look organised; kept the copy in the folder with more files ({nfiles(keep):,} vs {nfiles(m):,})']
        else:
            why = ['both locations look organised; keeper picked by folder depth, then the more descriptive name']
        if keep_flags:
            why = why + ['keeper is also in: ' + ', '.join(keep_flags)]
        plan.append({'confidence': conf, 'action': 'MOVE', 'size_bytes': size, 'size': fmt(size), 'hash': h,
                     'file': m, 'keep': keep, 'reason': '; '.join(why),
                     'from_folder': os.path.dirname(m), 'kept_in_folder': os.path.dirname(keep),
                     'quarantine_to': os.path.join(QUAR, m[3:])})

plan.sort(key=lambda r: (r['from_folder'].lower(), r['file'].lower()))
with open(os.path.join(S, f'dedupe_plan_{DRIVE}.csv'), 'w', newline='', encoding='utf-8-sig') as fh:
    w = csv.DictWriter(fh, fieldnames=list(plan[0].keys()) if plan else ['action'])
    w.writeheader()
    w.writerows(plan)

# ---- summary by folder pair, plus what stays behind in each source folder
def leftover(folder, moving):
    """Files directly in the folder that are NOT in the plan (incl. small files never scanned)."""
    n = b = 0
    try:
        with os.scandir('\\\\?\\' + folder) as it:
            for e in it:
                if e.is_file(follow_symlinks=False) and os.path.join(folder, e.name) not in moving:
                    n += 1
                    b += e.stat(follow_symlinks=False).st_size
    except OSError:
        return None
    return n, b


def folder_table(rows, moving):
    pairs, by_src = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    for r in rows:
        for d, k in ((pairs, (r['from_folder'], r['kept_in_folder'])), (by_src, r['from_folder'])):
            d[k][0] += 1
            d[k][1] += r['size_bytes']
    T = ['| Move from | Files | Size | Left in folder after move | Identical copies kept in |', '|---|---|---|---|---|']
    for src, (n, b) in sorted(by_src.items(), key=lambda kv: -kv[1][1]):
        lo = leftover(src, moving)
        left = 'unreadable' if lo is None else ('nothing (folder becomes empty)' if lo[0] == 0 else f'{lo[0]:,} files, {fmt(lo[1])}')
        kept = sorted(((k, v) for (s, k), v in pairs.items() if s == src), key=lambda kv: -kv[1][1])
        kept_txt = '<br>'.join(f'`{k}` ({v[0]:,})' for k, v in kept[:3]) + (f'<br>…and {len(kept) - 3} more' if len(kept) > 3 else '')
        T.append(f'| `{src}` | {n:,} | {fmt(b)} | {left} | {kept_txt} |')
    return T, len(by_src)


moving = {r['file'] for r in plan}
clear = [r for r in plan if r['confidence'] == 'clear']
rule = [r for r in plan if r['confidence'] == 'user-rule']
review = [r for r in plan if r['confidence'] == 'review']
sz = lambda rows: fmt(sum(r['size_bytes'] for r in rows))
L = [f'# De-duplication plan for {DRIVE}: (review before anything moves)', '',
     f'Generated {time.strftime("%Y-%m-%d %H:%M")}. **Nothing has been moved.** This is a proposal.', '',
     f'| | Files | Size |', '|---|---|---|',
     f'| **A. Clear cases**: the copy being moved is in a camera-dump, staging or copy folder, and the copy that stays is not | {len(clear):,} | {sz(clear)} |',
     f'| **R. Your rule** (keep under {RULES or "-"}) | {len(rule):,} | {sz(rule)} |',
     f'| **B. Judgment calls**: both locations look organised; you decide | {len(review):,} | {sz(review)} |', '',
     f'- Every planned file has an identical copy that stays on {DRIVE}: (same BLAKE2b hash), and is re-hashed right before moving.',
     f'- Quarantine: `{QUAR}\\<original path>`. Same drive, so moves are instant, need no free space, and can be undone.',
     f'- Sets with a copy inside a video-editing/project folder: {len(skipped_protected):,}. Project copies are never moved; '
     'outside the project, the best-organised copy is also kept.',
     f'- Files skipped because they changed or disappeared since the scan: {stale:,}',
     '- **Only files of 10 MB or larger were scanned.** Smaller files (JPEG previews, XMP sidecars, etc.) are never moved; '
     '"Left in folder" shows what remains.', '']
t, n = folder_table(clear, moving)
L += [f'## A. Clear cases ({n} folders)', ''] + t
if rule:
    t, n = folder_table(rule, moving)
    L += ['', f'## R. Your rule: keep copies under {RULES} ({n} folders)', ''] + t
t, n = folder_table(review, moving)
L += ['', f'## B. Judgment calls ({n} folders): both copies look organised', '',
      'The planner picked a keeper by folder depth and name only. Say which folder should win, or leave these alone.', ''] + t
if skipped_protected:
    L += ['', '## Sets involving project folders (project copies stay): largest', '', '| Size | Copies |', '|---|---|']
    for size, p in sorted(skipped_protected, key=lambda x: -x[0] * (len(x[1]) - 1))[:20]:
        L.append(f'| {fmt(size)} | ' + '<br>'.join(f'`{x}`' for x in p) + ' |')
L += ['', '## How to review', '',
      '1. Check section A. To exclude a folder, delete its rows from the CSV (Excel: filter `from_folder`) or tell Claude.',
      '2. For section B, say which folder should win, or leave them alone (default: they are NOT moved).',
      '3. The executor then does a dry run, and moves only after you approve, with a log and an undo script.']
with open(os.path.join(S, f'DEDUPE_PLAN_{DRIVE}.md'), 'w', encoding='utf-8') as fh:
    fh.write('\n'.join(L) + '\n')
print(f'clear: {len(clear):,} files / {sz(clear)}; rule: {len(rule):,} files / {sz(rule)}; review: {len(review):,} files / {sz(review)}; '
      f'{len(skipped_protected):,} project sets; {stale} stale')
