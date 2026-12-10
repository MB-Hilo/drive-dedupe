"""Progress reporting for long scans and hashing jobs: percent, speed and ETA, per drive and overall. Standard library only.

In a terminal, one status line updates in place every second. When output goes to a file or another program (a log, or
an AI agent running the script in the background), a full timestamped line is printed every 30 s instead.

Speed is measured over the last few minutes, so the ETA adapts when a drive slows down. Drives are read in
parallel, so the overall ETA is the slowest drive's ETA. Output is ASCII only, so it also works when redirected to a file
on Windows.

    with Progress('full hash', {'D': (files, bytes), 'E': (files, bytes)}, unit='bytes') as p:
        ...  p.add('D', files=1, nbytes=size)  /  p.drive_done('D')
"""
import collections, os, shutil, sys, threading, time

TTY = sys.stdout.isatty()
EVERY = float(os.environ.get("PROGRESS_EVERY", 1 if TTY else 30))  # seconds between status updates
_out = threading.Lock()
_status = ''  # the in-place status line currently on screen (terminal only)


def _write(text):
    global _status
    with _out:
        if TTY:
            width = max(shutil.get_terminal_size((120, 20)).columns - 1, 20)
            text = text[:width]
            sys.stdout.write('\r' + text + ' ' * max(len(_status) - len(text), 0))
            _status = text
        else:
            sys.stdout.write(time.strftime('%H:%M:%S ') + text + '\n')
        sys.stdout.flush()


def log(*a):
    """Print a timestamped line, keeping the live status line intact."""
    global _status
    msg = time.strftime('%H:%M:%S ') + ' '.join(str(x) for x in a)
    with _out:
        if TTY and _status:
            sys.stdout.write('\r' + ' ' * len(_status) + '\r' + msg + '\n' + _status)
        else:
            sys.stdout.write(msg + '\n')
        sys.stdout.flush()


def human(n):
    n = float(n)
    for u in ('B', 'KB', 'MB', 'GB'):
        if abs(n) < 1024:
            return f'{n:.1f} {u}' if u != 'B' else f'{n:.0f} B'
        n /= 1024
    return f'{n:.2f} TB'


def dur(s):
    s = int(s)
    if s < 60:
        return f'{s}s'
    if s < 3600:
        return f'{s // 60}m{s % 60:02d}s'
    if s < 86400:
        return f'{s // 3600}h{s % 3600 // 60:02d}m'
    return f'{s // 86400}d{s % 86400 // 3600}h'


class Progress:
    """Thread-safe progress for one phase of work spread over drives.

    totals: {drive: (total_files or None, total_bytes or None)}
    unit:   'bytes' when reading data is the work (full hash), 'files' when seeks are (quick hash, verify of small files)
    estimated: totals are guesses (listing uses the drive's used space): show '~' and stop at 99%
    """

    def __init__(self, title, totals, unit='bytes', estimated=False, window=180):
        self.title, self.unit, self.estimated, self.window = title, unit, estimated, window
        self.tot = {d: tuple(t) for d, t in totals.items()}
        self.cnt = {d: [0, 0, 0] for d in totals}  # files, bytes, errors
        self.done = {}  # drive -> seconds it took
        self.samples = {d: collections.deque() for d in totals}
        self.lock = threading.Lock()
        self.t0 = time.time()
        self._stop = threading.Event()

    # ---- counting (called from worker threads)
    def add(self, drive, files=0, nbytes=0, errors=0):
        with self.lock:
            c = self.cnt[drive]
            c[0] += files; c[1] += nbytes; c[2] += errors

    def drive_done(self, drive, note=''):
        with self.lock:
            self.done[drive] = time.time() - self.t0
            f, b, e = self.cnt[drive]
        log(f'  {self.title}: {drive}: done, {f:,} files, {human(b)} in {dur(self.done[drive])}'
            + (f', {e:,} unreadable' if e else '') + (f' {note}' if note else ''))

    # ---- rendering
    def _metric(self, d):
        return self.cnt[d][1] if self.unit == 'bytes' else self.cnt[d][0]

    def _total(self, d):
        return self.tot[d][1] if self.unit == 'bytes' else self.tot[d][0]

    def _rate(self, d, now):
        s = self.samples[d]
        s.append((now, self._metric(d)))
        while len(s) > 2 and now - s[0][0] > self.window:
            s.popleft()
        dt = now - s[0][0]
        return (s[-1][1] - s[0][1]) / dt if dt >= 3 else None

    def _rate_str(self, r):
        if r is None:
            return '...'
        return f'{human(r)}/s' if self.unit == 'bytes' else f'{r:,.0f} files/s' if r >= 10 else f'{r:.1f} files/s'

    def _pct(self, m, t):
        p = 100 * m / t if t else 0
        return min(p, 99) if self.estimated else min(p, 100)

    def render(self):
        now = time.time()
        with self.lock:
            parts, etas, m_all, t_all, rate_all, known = [], [], 0, 0, None, True
            for d in self.tot:
                m, t = self._metric(d), self._total(d)
                r = self._rate(d, now)
                if d in self.done:
                    parts.append(f'{d} done')
                    m_all += m; t_all += m
                    continue
                if r is not None:
                    rate_all = (rate_all or 0) + r
                if t is None:
                    known = False
                    parts.append(f'{d} {self.cnt[d][0]:,} files {self._rate_str(r)}')
                    continue
                m_all += m; t_all += t
                eta = (t - m) / r if r else None
                if eta is not None:
                    etas.append(eta)
                parts.append(f'{d} {"~" if self.estimated else ""}{self._pct(m, t):.0f}% {self._rate_str(r)}'
                             + (f' {dur(eta)}' if eta is not None else ''))
            files = sum(c[0] for c in self.cnt.values())
            nbytes = sum(c[1] for c in self.cnt.values())
            errs = sum(c[2] for c in self.cnt.values())
        head = f'{self.title}:'
        if known and t_all:
            head += f' {"~" if self.estimated else ""}{self._pct(m_all, t_all):.0f}% |'
        tf = sum(t[0] for t in self.tot.values() if t[0]) if all(t[0] for t in self.tot.values()) else None
        tb = sum(t[1] for t in self.tot.values() if t[1]) if all(t[1] for t in self.tot.values()) else None
        head += f' {files:,}' + (f'/{tf:,}' if tf and not self.estimated else '') + ' files'
        head += f' | {human(nbytes)}' + (f'/{"~" if self.estimated else ""}{human(tb)}' if tb else '')
        if rate_all is not None:
            head += f' | {self._rate_str(rate_all)}'
        if known and len(etas) and len(etas) + len(self.done) == len(self.tot):
            eta = max(etas)
            head += f' | ETA {"~" if self.estimated else ""}{dur(eta)} (about {time.strftime("%H:%M", time.localtime(now + eta))})'
        if errs:
            head += f' | {errs:,} unreadable'
        head += f' | {dur(now - self.t0)} elapsed'
        return head + ('  [' + ' | '.join(parts) + ']' if len(self.tot) > 1 or not known else '')

    # ---- lifecycle
    def _loop(self):
        last = 0
        while not self._stop.wait(1):
            now = time.time()
            if now - last >= EVERY:
                last = now
                _write(self.render())
            else:
                with self.lock:  # keep sampling for the rate even between printed lines
                    for d in self.tot:
                        if d not in self.done:
                            self._rate(d, now)

    def __enter__(self):
        if TTY:
            _write(self.render())
        threading.Thread(target=self._loop, daemon=True).start()
        return self

    def __exit__(self, *exc):
        global _status
        self._stop.set()
        with self.lock:
            files = sum(c[0] for c in self.cnt.values())
            nbytes = sum(c[1] for c in self.cnt.values())
            errs = sum(c[2] for c in self.cnt.values())
        el = time.time() - self.t0
        with _out:
            if TTY and _status:
                sys.stdout.write('\r' + ' ' * len(_status) + '\r')
                _status = ''
        log(f'{self.title}: finished, {files:,} files, {human(nbytes)} in {dur(el)}'
            + (f' (avg {human(nbytes / el)}/s)' if el > 1 and nbytes else '')
            + (f', {errs:,} unreadable' if errs else ''))
        return False


class Counted:
    """Wraps a binary file so hashlib.file_digest reports bytes as it reads them (progress inside huge files)."""

    def __init__(self, f, tick):
        self.f, self.tick = f, tick

    def readable(self):
        return True

    def readinto(self, b):
        n = self.f.readinto(b)
        if n:
            self.tick(n)
        return n
