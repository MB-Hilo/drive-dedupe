"""Read-only backup coverage: which files under a SOURCE folder have an identical copy on another drive.

Reads files_all.csv (from full_list.py). A copy = same size + same BLAKE2b hash of the first and last 64 KB
(the whole file when it is <= 128 KB), cached in hash_cache.sqlite like dupe_inventory.py. Never modifies files.

  py backup_status.py photos D:\\Photos                      any other drive counts as a backup
  py backup_status.py work D:\\Work E:\\Work H:\\Work --pool-same  only the other listed folders count (sync check)

Writes backup_status_<label>_folders.csv (per folder) and backup_status_<label>_files.csv (every source file).
"""
import csv, ctypes, hashlib, os, sqlite3, sys, threading, time
from collections import defaultdict
from progress import Progress

S = os.path.dirname(os.path.abspath(__file__))
LABEL, SOURCES = sys.argv[1], [a.rstrip('\\') for a in sys.argv[2:] if not a.startswith('--')]
POOL_SAME = '--pool-same' in sys.argv  # candidates only inside the other SOURCES (sync check)
EDGE = 64 * 1024
MAX_CAND = 12  # same-size candidates hashed per file when no same-name copy matched
if os.name == 'nt':
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000041)


def under(p, roots):
    pl = p.lower()
    return next((r for r in roots if pl.startswith(r.lower() + '\\')), None)


files = []  # (path, size, mtime)
with open(os.path.join(S, 'files_all.csv'), encoding='utf-8', newline='') as fh:
    for r in csv.DictReader(fh):
        files.append((r['path'], int(r['size_bytes']), int(r['mtime'])))
src = [f for f in files if under(f[0], SOURCES)]
pool = [f for f in files if under(f[0], SOURCES)] if POOL_SAME else files
by_size = defaultdict(list)
for f in pool:
    by_size[f[1]].append(f)
print(f'{len(src):,} source files, {sum(f[1] for f in src)/2**30:.1f} GiB; pool {len(pool):,} files', flush=True)

# choose candidates: other drive (and, with --pool-same, another listed root); same-name first
need, cands = {}, {}
for p, s, m in src:
    root = under(p, SOURCES)
    c = [f for f in by_size.get(s, ()) if f[0][0].upper() != p[0].upper() and (not POOL_SAME or under(f[0], SOURCES) != root)]
    name = os.path.basename(p).lower()
    c.sort(key=lambda f: os.path.basename(f[0]).lower() != name)
    same = [f for f in c if os.path.basename(f[0]).lower() == name]
    c = same + [f for f in c if f not in same][:MAX_CAND] if s >= 4096 else same[:MAX_CAND]  # tiny files: name must match
    cands[p] = c
    if c:
        need[p] = (s, m)
        for f in c:
            need[f[0]] = (f[1], f[2])
print(f'{sum(1 for v in cands.values() if v):,} source files have same-size candidates; {len(need):,} files to quick-hash', flush=True)

db = sqlite3.connect(os.path.join(S, 'hash_cache.sqlite'), check_same_thread=False)
db.execute('CREATE TABLE IF NOT EXISTS h(path TEXT, kind TEXT, size INT, mtime INT, hash TEXT, PRIMARY KEY(path, kind))')
cache = {(p, s, m): h for p, s, m, h in db.execute("SELECT path, size, mtime, hash FROM h WHERE kind='p'")}
lock = threading.Lock()
H, new = {}, []


def quick(path, size):
    h = hashlib.blake2b(digest_size=16)
    with open('\\\\?\\' + path, 'rb') as f:
        if size <= 2 * EDGE:
            h.update(f.read())
        else:
            h.update(f.read(EDGE)); f.seek(size - EDGE); h.update(f.read(EDGE))
    return 'p' + h.hexdigest()


per_drive = defaultdict(list)
for p, (s, m) in need.items():
    if (p, s, m) in cache:
        H[p] = cache[(p, s, m)]
    else:
        per_drive[p[0].upper()].append((p, s, m))
print(f'{len(H):,} quick hashes from cache', flush=True)


def work(d, lst, prog):
    for p, s, m in lst:
        try:
            h = quick(p, s)
        except OSError:
            h = None
        prog.add(d, files=1, nbytes=min(s, 2 * EDGE), errors=int(h is None))
        with lock:
            if h:
                H[p] = h; new.append((p, 'p', s, m, h))
    prog.drive_done(d)


# seeks are the work here (two small reads per file), so progress and ETA count files
with Progress('quick hash', {d: (len(v), None) for d, v in per_drive.items()}, unit='files') as prog:
    ts = [threading.Thread(target=work, args=(d, v, prog)) for d, v in per_drive.items()]
    [t.start() for t in ts]; [t.join() for t in ts]
db.executemany('INSERT OR REPLACE INTO h VALUES (?,?,?,?,?)', new); db.commit()

out_files = os.path.join(S, f'backup_status_{LABEL}_files.csv')
fold = defaultdict(lambda: [0, 0, 0, 0, defaultdict(int)])  # files, bytes, backed files, backed bytes, drives
with open(out_files, 'w', newline='', encoding='utf-8-sig') as fh:
    w = csv.writer(fh); w.writerow(['path', 'size_bytes', 'backed_up', 'copies_on', 'example_copy'])
    for p, s, m in src:
        hp = H.get(p)
        hits = [f[0] for f in cands[p] if hp and H.get(f[0]) == hp]
        drives = sorted({h[0].upper() for h in hits})
        w.writerow([p, s, 'yes' if hits else 'no', ''.join(drives), hits[0] if hits else ''])
        d = os.path.dirname(p)
        a = fold[d]; a[0] += 1; a[1] += s
        if hits:
            a[2] += 1; a[3] += s
            for x in drives:
                a[4][x] += s
out_f = os.path.join(S, f'backup_status_{LABEL}_folders.csv')
with open(out_f, 'w', newline='', encoding='utf-8-sig') as fh:
    w = csv.writer(fh); w.writerow(['folder', 'files', 'bytes', 'backed_files', 'backed_bytes', 'pct_bytes_backed', 'copies_on'])
    for d in sorted(fold):
        a = fold[d]
        w.writerow([d, a[0], a[1], a[2], a[3], round(100 * a[3] / a[1], 1) if a[1] else 100.0,
                    ' '.join(f'{k}:{v/2**30:.2f}GiB' for k, v in sorted(a[4].items()))])
tb = sum(a[1] for a in fold.values()); bb = sum(a[3] for a in fold.values())
print(f'DONE {LABEL}: {bb/2**30:.1f} of {tb/2**30:.1f} GiB backed up ({100*bb/max(tb,1):.1f}%) -> {out_f}', flush=True)
