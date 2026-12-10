"""Execute an approved same-drive de-duplication plan by MOVING files into <D>:\\_dupes_quarantine. Never deletes.

  py dedupe_execute.py E verify  [--include clear,user-rule]
      Read-only dry run. Re-hashes every planned file AND its kept copy, checks both still match the plan hash,
      the kept copy is on the same drive, and the quarantine target is free. Writes dedupe_verified_<D>.csv.
  py dedupe_execute.py E execute
      Moves ONLY rows from dedupe_verified_<D>.csv, and only if neither file changed (size + modified time)
      since verification. Each move is a same-drive rename and is logged immediately to dedupe_moves_<D>_<time>.csv.
  py dedupe_execute.py E undo dedupe_moves_<D>_<time>.csv
      Moves everything in that log back to its original path (skips any original path that is occupied).
"""
import csv, ctypes, hashlib, os, sys, time
from progress import Counted, Progress, log

S = os.path.dirname(os.path.abspath(__file__))
DRIVE, MODE = sys.argv[1].upper()[0], sys.argv[2]
LP = lambda p: '\\\\?\\' + p


def fmt(n):
    n = float(n)
    for u in ('B', 'KB', 'MB', 'GB'):
        if n < 1024:
            return f'{n:.1f} {u}'
        n /= 1024
    return f'{n:.2f} TB'


def blake(p, tick=None):  # identical to dupe_inventory.py's full hash; tick(n) reports bytes as they are read
    with open(LP(p), 'rb', buffering=0) as f:
        return hashlib.file_digest(Counted(f, tick) if tick else f, lambda: hashlib.blake2b(digest_size=20)).hexdigest()


def stat(p):
    st = os.stat(LP(p))
    return st.st_size, st.st_mtime_ns


def same_drive(*ps):
    return all(p[:2].upper() == f'{DRIVE}:' for p in ps)


if os.name == 'nt':  # keep the PC awake while this runs; released on exit
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000041)

VERIFIED = os.path.join(S, f'dedupe_verified_{DRIVE}.csv')

if MODE == 'verify':
    inc = set((sys.argv[sys.argv.index('--include') + 1] if '--include' in sys.argv else 'clear,user-rule').split(','))
    rows = [r for r in csv.DictReader(open(os.path.join(S, f'dedupe_plan_{DRIVE}.csv'), encoding='utf-8-sig'))
            if r['confidence'] in inc]
    total = sum(int(r['size_bytes']) for r in rows)
    log(f'Verifying {len(rows):,} planned moves ({fmt(total)}), confidence in {sorted(inc)}. Nothing will be moved.')
    work = total + sum({r['keep']: int(r['size_bytes']) for r in rows}.values())  # each file + each kept copy once
    hcache, ok, problems = {}, [], []
    prog = Progress(f'verify {DRIVE} (re-hash file + kept copy)', {DRIVE: (len(rows), work)}, unit='bytes').__enter__()
    tick = lambda n: prog.add(DRIVE, nbytes=n)
    for r in rows:
        src, keep, dst, h = r['file'], r['keep'], r['quarantine_to'], r['hash']
        why = None
        try:
            if not same_drive(src, keep, dst):
                why = 'not all on the same drive'
            elif os.path.lexists(LP(dst)):
                why = 'quarantine target already exists'
            else:
                for p in (keep, src):
                    if p not in hcache:
                        hcache[p] = blake(p, tick)
                if hcache[keep] != hcache[src]:
                    why = 'kept copy and this file are no longer identical'
                elif len(h) == 40 and hcache[src] != h:  # plan hash from dupe_inventory (BLAKE2b-160); other
                    why = 'file changed since the scan'    # tools' hashes (e.g. Krokiet) differ, so the pair check above is the proof
        except OSError as e:
            why = f'unreadable or missing: {e.strerror}'
        if why:
            problems.append({**r, 'problem': why})
        else:
            ss, sm = stat(src)
            ks, km = stat(keep)
            ok.append({'file': src, 'size': ss, 'mtime_ns': sm, 'keep': keep, 'keep_size': ks, 'keep_mtime_ns': km,
                       'hash': hcache[src], 'quarantine_to': dst})
        prog.add(DRIVE, files=1, errors=int(bool(why) and why.startswith('unreadable')))
    prog.__exit__(None, None, None)
    with open(VERIFIED, 'w', newline='', encoding='utf-8-sig') as fh:
        w = csv.DictWriter(fh, fieldnames=['file', 'size', 'mtime_ns', 'keep', 'keep_size', 'keep_mtime_ns', 'hash', 'quarantine_to'])
        w.writeheader(); w.writerows(ok)
    if problems:
        with open(os.path.join(S, f'dedupe_problems_{DRIVE}.csv'), 'w', newline='', encoding='utf-8-sig') as fh:
            w = csv.DictWriter(fh, fieldnames=list(problems[0].keys()))
            w.writeheader(); w.writerows(problems)
    log(f'DRY RUN DONE: {len(ok):,} verified ({fmt(sum(x["size"] for x in ok))}), {len(problems):,} problems '
        f'(excluded{", see dedupe_problems_" + DRIVE + ".csv" if problems else ""}). Nothing was moved.')

elif MODE == 'execute':
    rows = list(csv.DictReader(open(VERIFIED, encoding='utf-8-sig')))
    stamp = time.strftime('%Y%m%d_%H%M%S')
    logpath = os.path.join(S, f'dedupe_moves_{DRIVE}_{stamp}.csv')
    log(f'Moving {len(rows):,} verified files into {DRIVE}:\\_dupes_quarantine. Log: {logpath}')
    moved = skipped = 0
    with open(logpath, 'w', newline='', encoding='utf-8-sig') as fh, \
            Progress(f'move {DRIVE} to quarantine', {DRIVE: (len(rows), None)}, unit='files') as prog:
        w = csv.writer(fh)
        w.writerow(['moved_at', 'original', 'quarantine', 'size', 'hash', 'kept_copy'])
        for r in rows:
            prog.add(DRIVE, files=1, nbytes=int(r['size']))
            src, dst, keep = r['file'], r['quarantine_to'], r['keep']
            try:
                if not same_drive(src, dst, keep):
                    raise OSError(0, 'not same drive')
                if stat(src) != (int(r['size']), int(r['mtime_ns'])):
                    raise OSError(0, 'file changed since verification')
                if stat(keep) != (int(r['keep_size']), int(r['keep_mtime_ns'])):
                    raise OSError(0, 'kept copy changed since verification')
                if os.path.lexists(LP(dst)):
                    raise OSError(0, 'quarantine target exists')
                os.makedirs(LP(os.path.dirname(dst)), exist_ok=True)
                os.rename(LP(src), LP(dst))  # same volume: a rename, never a copy+delete
                w.writerow([time.strftime('%Y-%m-%d %H:%M:%S'), src, dst, r['size'], r['hash'], keep])
                fh.flush()
                moved += 1
            except OSError as e:
                skipped += 1
                log(f'  skipped {src}: {e.strerror}')
    log(f'DONE: moved {moved:,} files ({fmt(sum(int(r["size"]) for r in rows))} planned), skipped {skipped}. '
        f'Undo: py dedupe_execute.py {DRIVE} undo "{logpath}"')

elif MODE == 'undo':
    rows = list(csv.DictReader(open(sys.argv[3], encoding='utf-8-sig')))
    back = skipped = 0
    for r in reversed(rows):
        try:
            if os.path.lexists(LP(r['original'])):
                raise OSError(0, 'original path is occupied')
            os.makedirs(LP(os.path.dirname(r['original'])), exist_ok=True)
            os.rename(LP(r['quarantine']), LP(r['original']))
            back += 1
        except OSError as e:
            skipped += 1
            log(f'  could not restore {r["original"]}: {e.strerror}')
    log(f'UNDO DONE: restored {back:,}, skipped {skipped}')
else:
    sys.exit(__doc__)
