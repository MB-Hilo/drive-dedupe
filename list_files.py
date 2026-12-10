"""Read-only: list every file >= MIN_MB on the given drives into OUT_CSV (path, size_bytes).
Usage: py list_files.py OUT_CSV [DRIVE_LETTERS] [MIN_MB]"""
import csv, os, shutil, sys, threading, time
from progress import Progress, log

OUT = sys.argv[1]
ROOTS = [c.upper() + ':\\' for c in (sys.argv[2] if len(sys.argv) > 2 else 'DEGH')]
MIN = int(float(sys.argv[3] if len(sys.argv) > 3 else 10) * 1024 * 1024)
SKIP = {'$recycle.bin', 'system volume information', '$windows.~bt', '$windows.~ws', '_dupes_quarantine'}


def scan(root, out, prog):
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            with os.scandir('\\\\?\\' + d) as it:
                for e in it:
                    try:
                        if e.is_symlink() or (hasattr(e, 'is_junction') and e.is_junction()):
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if e.name.lower() not in SKIP:
                                stack.append(os.path.join(d, e.name))
                        elif e.is_file(follow_symlinks=False):
                            s = e.stat(follow_symlinks=False).st_size
                            prog.add(root, files=1, nbytes=s)
                            if s >= MIN:
                                out.append((os.path.join(d, e.name), s))
                    except OSError:
                        prog.add(root, errors=1)
        except OSError:
            prog.add(root, errors=1)
    prog.drive_done(root, f'({len(out):,} files listed)')


def used(root):
    try:
        return shutil.disk_usage(root).used
    except OSError:
        return None


res = {r: [] for r in ROOTS}
with Progress('listing', {r: (None, used(r)) for r in ROOTS}, unit='bytes', estimated=True) as prog:
    ts = [threading.Thread(target=scan, args=(r, res[r], prog)) for r in ROOTS]
    for t in ts: t.start()
    for t in ts: t.join()
with open(OUT, 'w', newline='', encoding='utf-8') as fh:
    w = csv.writer(fh)
    w.writerow(['path', 'size_bytes'])
    for r in ROOTS:
        w.writerows(sorted(res[r]))
log('done', OUT)
