"""Read-only duplicate inventory across drives.

Never modifies, moves or deletes any scanned file. Writes only into OUT_DIR.

Method: group by size -> hash first+last 64 KB -> full BLAKE2b hash of what still collides.
Hashes are cached in OUT_DIR/hash_cache.sqlite (keyed by path+size+mtime) so reruns are fast.

Categories of duplicate copies:
  A  same drive, extra copies (different folders, or same folder under another name)
  B  across drives, deliberate-looking backup (same parent-folder\\filename on both drives)
  C  across drives, scattered (same content, unrelated folder/filename)

Usage: py dupe_inventory.py OUT_DIR [DRIVE_LETTERS]   e.g.  py dupe_inventory.py C:\\out DEGH
"""
import csv
import hashlib
import os
import queue
import shutil
import sqlite3
import sys
import threading
import time
from collections import defaultdict
from itertools import combinations

from progress import Counted, Progress, log

OUT = sys.argv[1]
_arg = sys.argv[2] if len(sys.argv) > 2 else 'DEGH'
ROOTS = _arg.split(';') if ':' in _arg else [c.upper() + ':\\' for c in _arg]  # ';'-separated paths for testing
MIN_SIZE = int(float(sys.argv[3]) * 1024 * 1024) if len(sys.argv) > 3 else 1  # optional 3rd arg: minimum size in MB
SKIP_DIRS = {'$recycle.bin', 'system volume information', '$windows.~bt', '$windows.~ws', '_dupes_quarantine'}
EDGE = 64 * 1024  # bytes hashed at each end in the quick pass


def lp(p):  # long-path form so >260-char paths work
    return '\\\\?\\' + p


def human(n):
    n = float(n)
    for u in ('B', 'KB', 'MB', 'GB'):
        if n < 1024:
            return f'{n:.1f} {u}'
        n /= 1024
    return f'{n:.2f} TB'


# ---------------------------------------------------------------- scan
def scan(root, prog):
    """prog counts every file seen (any size), so progress can be estimated against the drive's used space."""
    files, errors, stack = [], 0, [root]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(lp(d)) as it:
                for e in it:
                    try:
                        if e.is_symlink() or (hasattr(e, 'is_junction') and e.is_junction()):
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if e.name.lower() not in SKIP_DIRS:
                                stack.append(os.path.join(d, e.name))
                        elif e.is_file(follow_symlinks=False):
                            st = e.stat(follow_symlinks=False)
                            prog.add(root, files=1, nbytes=st.st_size)
                            if st.st_size >= MIN_SIZE:
                                files.append((os.path.join(d, e.name), st.st_size, st.st_mtime_ns))
                    except OSError:
                        errors += 1
                        prog.add(root, errors=1)
        except OSError:
            errors += 1
            prog.add(root, errors=1)
    return files, errors


def used_bytes(root):
    try:
        return shutil.disk_usage(root).used
    except OSError:
        return None


# ---------------------------------------------------------------- hashing
def partial_hash(path, size):
    h = hashlib.blake2b(digest_size=16)
    with open(lp(path), 'rb') as f:
        if size <= 2 * EDGE:
            h.update(f.read())
        else:
            h.update(f.read(EDGE))
            f.seek(size - EDGE)
            h.update(f.read(EDGE))
    return h.hexdigest()


def full_hash(path, tick=None):
    """tick(n) is called as bytes are read, so progress moves inside huge files too."""
    with open(lp(path), 'rb', buffering=0) as f:
        return hashlib.file_digest(Counted(f, tick) if tick else f, lambda: hashlib.blake2b(digest_size=20)).hexdigest()


def hash_stage(kind, items, db):
    """items: (path, size, mtime). One thread per drive so the physical disks read in parallel."""
    cached = {p: (s, m, h) for p, s, m, h in
              db.execute('SELECT path, size, mtime, hash FROM h WHERE kind=?', (kind,))}
    out, todo = {}, defaultdict(list)
    for path, size, mtime in items:
        c = cached.get(path)
        if c and c[0] == size and c[1] == mtime:
            out[path] = c[2]
        else:
            todo[path[0]].append((path, size, mtime))
    del cached
    total = {d: [len(v), sum(x[1] for x in v)] for d, v in todo.items()}
    log(f'{kind} hash: {len(out):,} from cache, {sum(t[0] for t in total.values()):,} files / '
        f'{human(sum(t[1] for t in total.values()))} to ' + ('read' if kind == 'full' else 'sample (first + last 64 KB)'))
    q = queue.Queue(maxsize=10000)
    # quick pass: seeks are the work, so measure files; full pass: reading is the work, so measure bytes
    totals = {d: (t[0], t[1] if kind == 'full' else None) for d, t in total.items()}
    prog = Progress(f'{kind} hash', totals, unit='bytes' if kind == 'full' else 'files')

    def worker(d, lst):
        tick = lambda n: prog.add(d, nbytes=n)
        for path, size, mtime in sorted(lst):
            try:
                if kind == 'full':
                    h = full_hash(path, tick)
                else:
                    h = partial_hash(path, size)
                    prog.add(d, nbytes=min(size, 2 * EDGE))
                q.put((path, size, mtime, h))
                prog.add(d, files=1)
            except OSError:
                prog.add(d, files=1, errors=1)
        prog.drive_done(d)
        q.put(None)

    with prog:
        for d, lst in todo.items():
            threading.Thread(target=worker, args=(d, lst), daemon=True).start()
        live, buf = len(todo), []
        while live:
            try:
                item = q.get(timeout=5)
            except queue.Empty:
                item = ...
            if item is None:
                live -= 1
            elif item is not ...:
                out[item[0]] = item[3]
                buf.append((item[0], kind, item[1], item[2], item[3]))
            if len(buf) >= 2000 or (buf and not live):
                db.executemany('INSERT OR REPLACE INTO h VALUES (?,?,?,?,?)', buf)
                db.commit()
                buf.clear()
        if buf:
            db.executemany('INSERT OR REPLACE INTO h VALUES (?,?,?,?,?)', buf)
            db.commit()
    return out


# ---------------------------------------------------------------- report
def tail(p):  # parent folder + filename, case-insensitive
    return '\\'.join(p.lower().split('\\')[-2:])


def write_report(dup, res, scan_errs, elapsed):
    drive_total = {r[0]: sum(f[1] for f in res[r]) for r in ROOTS}
    drive_count = {r[0]: len(res[r]) for r in ROOTS}
    within_waste, covered = defaultdict(int), defaultdict(int)
    cat = {c: [0, 0, 0] for c in 'ABC'}  # groups, extra copies, extra bytes
    pairs = {c: defaultdict(lambda: [0, 0]) for c in 'ABC'}  # (folderA, folderB) -> files, bytes
    total_waste = 0

    dup.sort(key=lambda g: -g[0] * (len(g[2]) - 1))
    with open(os.path.join(OUT, 'duplicates.csv'), 'w', newline='', encoding='utf-8-sig') as fh:
        w = csv.writer(fh)
        w.writerow(['group', 'categories', 'copies', 'size_bytes', 'size', 'drive', 'folder', 'filename', 'hash'])
        for gid, (size, h, paths) in enumerate(dup, 1):
            byd = defaultdict(list)
            for p in paths:
                byd[p[0]].append(p)
            total_waste += size * (len(paths) - 1)
            flags = []
            a_extra = sum(len(v) - 1 for v in byd.values())
            if a_extra:
                flags.append('A')
                cat['A'][0] += 1; cat['A'][1] += a_extra; cat['A'][2] += a_extra * size
                for d, v in byd.items():
                    if len(v) < 2:
                        continue
                    within_waste[d] += (len(v) - 1) * size
                    folders = sorted({os.path.dirname(p) for p in v})
                    for pr in ([(folders[0], folders[0])] if len(folders) == 1
                               else combinations(folders[:6], 2)):
                        pairs['A'][pr][0] += 1; pairs['A'][pr][1] += size
            if len(byd) > 1:
                tails = [{tail(p) for p in v} for v in byd.values()]
                c = 'B' if any(a & b for a, b in combinations(tails, 2)) else 'C'
                flags.append(c)
                cat[c][0] += 1; cat[c][1] += len(byd) - 1; cat[c][2] += (len(byd) - 1) * size
                for d in byd:
                    covered[d] += size
                for d1, d2 in combinations(sorted(byd), 2):
                    f1 = sorted({os.path.dirname(p) for p in byd[d1]})[:3]
                    f2 = sorted({os.path.dirname(p) for p in byd[d2]})[:3]
                    for a in f1:
                        for b in f2:
                            pairs[c][(a, b)][0] += 1; pairs[c][(a, b)][1] += size
            for p in paths:
                w.writerow([gid, '+'.join(flags), len(paths), size, human(size), p[0],
                            os.path.dirname(p), os.path.basename(p), h[1:]])

    names = {'A': 'folder_pairs_A_same_drive.csv', 'B': 'folder_pairs_B_cross_drive_backup.csv',
             'C': 'folder_pairs_C_cross_drive_scattered.csv'}
    for c, fn in names.items():
        with open(os.path.join(OUT, fn), 'w', newline='', encoding='utf-8-sig') as fh:
            w = csv.writer(fh)
            w.writerow(['folder_1', 'folder_2', 'identical_files', 'shared_bytes', 'shared'])
            for (a, b), (n, s) in sorted(pairs[c].items(), key=lambda kv: -kv[1][1]):
                w.writerow([a, b, n, s, human(s)])

    total = sum(drive_total.values())
    L = ['# Backup duplicate inventory', '',
         f'Drives: {", ".join(ROOTS)}  |  generated {time.strftime("%Y-%m-%d %H:%M")}  |  run time {elapsed/3600:.1f} h',
         '', '## Overall', '',
         f'- Only files of {human(MIN_SIZE)} or larger were scanned; all sizes below refer to those files.'
         if MIN_SIZE > 1 else '- All non-empty files were scanned.',
         f'- Files scanned: {sum(drive_count.values()):,} ({human(total)})',
         f'- Unique content (one copy of everything): **{human(total - total_waste)}**',
         f'- Extra copies: {human(total_waste)}', '',
         '| Category | Duplicate sets | Extra copies | Space taken by extra copies |', '|---|---|---|---|',
         f'| A: same drive, different folder/name | {cat["A"][0]:,} | {cat["A"][1]:,} | {human(cat["A"][2])} |',
         f'| B: across drives, looks like a deliberate backup | {cat["B"][0]:,} | {cat["B"][1]:,} | {human(cat["B"][2])} |',
         f'| C: across drives, unrelated folders/names | {cat["C"][0]:,} | {cat["C"][1]:,} | {human(cat["C"][2])} |',
         '', 'A set can be in A and also in B or C (for example, 2 copies on D: plus 1 on G:).', '',
         '## Per drive', '',
         '| Drive | Files | Used | Extra copies on same drive (A) | Also exists on another drive | **Only on this drive (no backup)** | Unreadable entries |',
         '|---|---|---|---|---|---|---|']
    for r in ROOTS:
        d = r[0]
        only = drive_total[d] - within_waste[d] - covered[d]
        L.append(f'| {r} | {drive_count[d]:,} | {human(drive_total[d])} | {human(within_waste[d])} | '
                 f'{human(covered[d])} | **{human(only)}** | {scan_errs[r]} |')
    titles = {'A': 'A: same drive, folders sharing identical files',
              'B': 'B: across drives, deliberate-looking backups',
              'C': 'C: across drives, scattered copies'}
    for c in 'ABC':
        L += ['', f'## Top folder pairs: {titles[c]}', '',
              '| Folder 1 | Folder 2 | Identical files | Shared |', '|---|---|---|---|']
        for (a, b), (n, s) in sorted(pairs[c].items(), key=lambda kv: -kv[1][1])[:30]:
            L.append(f'| `{a}` | `{b}` | {n:,} | {human(s)} |' if a != b else
                     f'| `{a}` | (same folder, different names) | {n:,} | {human(s)} |')
        L.append(f'\nFull list: `{names[c]}`')
    L += ['', '## Largest duplicate sets', '', '| Size | Copies | Example paths |', '|---|---|---|']
    for size, h, paths in dup[:25]:
        L.append(f'| {human(size)} | {len(paths)} | ' + '<br>'.join(f'`{p}`' for p in paths[:4])
                 + (' …' if len(paths) > 4 else '') + ' |')
    L += ['', 'Every duplicate file: `duplicates.csv` (open it in Excel and filter by `categories` / `drive`).']
    with open(os.path.join(OUT, 'REPORT.md'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(L) + '\n')


# ---------------------------------------------------------------- main
def main():
    t0 = time.time()
    # Keep Windows from idle-sleeping while this process runs (ES_CONTINUOUS|ES_SYSTEM_REQUIRED|ES_AWAYMODE_REQUIRED).
    # Released automatically when the process exits.
    if os.name == 'nt':
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000041)
    os.makedirs(OUT, exist_ok=True)
    db = sqlite3.connect(os.path.join(OUT, 'hash_cache.sqlite'))
    db.execute('CREATE TABLE IF NOT EXISTS h(path TEXT, kind TEXT, size INT, mtime INT, hash TEXT, '
               'PRIMARY KEY(path, kind))')

    log('Step 1/4: listing files on', ', '.join(ROOTS))
    res, errs = {}, {}
    # the % is an estimate: bytes seen so far against each drive's used space
    prog = Progress('listing', {r: (None, used_bytes(r)) for r in ROOTS}, unit='bytes', estimated=True)

    def do_scan(r):
        res[r], errs[r] = scan(r, prog)
        prog.drive_done(r, f'({len(res[r]):,} files of {human(MIN_SIZE)} or more, {human(sum(f[1] for f in res[r]))})')

    with prog:
        ths = [threading.Thread(target=do_scan, args=(r,)) for r in ROOTS]
        for t in ths: t.start()
        for t in ths: t.join()

    by_size = defaultdict(list)
    for r in ROOTS:
        for f in res[r]:
            by_size[f[1]].append(f)
    cands = [f for fs in by_size.values() if len(fs) > 1 for f in fs]
    del by_size
    log(f'{len(cands):,} files share a size with another file')

    log('Step 2/4: quick hash (first + last 64 KB) of files that share a size')
    ph = hash_stage('partial', cands, db)
    groups = defaultdict(list)
    for f in cands:
        if f[0] in ph:
            groups[(f[1], ph[f[0]])].append(f)
    groups = {k: v for k, v in groups.items() if len(v) > 1}
    del ph, cands

    need_full = [f for (size, _), fs in groups.items() if size > 2 * EDGE for f in fs]
    log('Step 3/4: full BLAKE2b hash of files whose quick hash still matches')
    fh = hash_stage('full', need_full, db)
    final = defaultdict(list)
    for (size, h), fs in groups.items():
        for f in fs:
            if size <= 2 * EDGE:          # quick pass already read the whole file
                final[(size, 'p' + h)].append(f[0])
            elif f[0] in fh:
                final[(size, 'f' + fh[f[0]])].append(f[0])

    log('Step 4/4: checking for hard links and writing the report')
    dup = []
    for (size, h), paths in final.items():
        if len(paths) < 2:
            continue
        seen, keep = set(), []
        for p in paths:
            try:
                ino = os.stat(lp(p)).st_ino
            except OSError:
                ino = 0
            if ino and (p[0], ino) in seen:
                continue  # same physical file, not a copy
            seen.add((p[0], ino))
            keep.append(p)
        if len(keep) > 1:
            dup.append((size, h, sorted(keep)))

    write_report(dup, res, errs, time.time() - t0)
    log(f'Done in {(time.time()-t0)/3600:.2f} h. Report: {os.path.join(OUT, "REPORT.md")}')


if __name__ == '__main__':
    main()
