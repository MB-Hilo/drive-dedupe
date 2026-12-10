"""Read-only: list EVERY file (any size) on the given drives into OUT_CSV (path, size_bytes, mtime).
Usage: py full_list.py OUT_CSV [DRIVE_LETTERS]"""
import csv, os, shutil, sys, threading, time
from progress import Progress, log

OUT = sys.argv[1]
ROOTS = [c.upper() + ':\\' for c in (sys.argv[2] if len(sys.argv) > 2 else 'DEGH')]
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
                            st = e.stat(follow_symlinks=False)
                            prog.add(root, files=1, nbytes=st.st_size)
                            out.append((os.path.join(d, e.name), st.st_size, int(st.st_mtime)))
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
    w.writerow(['path', 'size_bytes', 'mtime'])
    for r in ROOTS:
        w.writerows(sorted(res[r]))
log('done', OUT)
