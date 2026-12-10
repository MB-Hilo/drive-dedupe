"""Build storage_map.html from files_10mb.csv (all files) + duplicates.csv (hash groups).
Reads only files in this folder plus drive labels/free space. Usage: py build_storage_map.py

The page is the template with two placeholders filled in: the vendored d3-hierarchy and one JSON blob.
render(data, out) is the reusable part; see examples/make_demo.py and docs/DATA_FORMAT.md for the blob's shape."""
import csv, ctypes, glob, json, os, shutil, time

S = os.path.dirname(os.path.abspath(__file__))
MIN_MB = 10


def render(data, out):
    """Write the self-contained map page for `data` to `out`. Returns the page size in bytes."""
    blob = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    with open(os.path.join(S, 'storage_map.template.html'), encoding='utf-8') as fh:
        html = fh.read()
    with open(os.path.join(S, 'vendor', 'd3-hierarchy.min.js'), encoding='utf-8') as fh:
        d3 = fh.read()
    html = html.replace('/*D3*/', d3, 1).replace('__DATA__', blob, 1)
    with open(out, 'w', encoding='utf-8') as fh:
        fh.write(html)
    return len(html)


def volume_label(root):
    buf = ctypes.create_unicode_buffer(261)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(root, buf, 261, None, None, None, None, 0)
    return buf.value if ok else ''


def to_json(node, name):
    kids = [to_json(c, n) for n, c in sorted(node['d'].items())]
    kids += [list(f) for f in sorted(node['f'])]  # [name, size, gid] or, in quarantine, [name, size, -1, info index]
    return [name, kids]


def main():
    files = {}
    with open(os.path.join(S, 'files_10mb.csv'), encoding='utf-8', newline='') as fh:
        for row in csv.DictReader(fh):
            files[row['path']] = int(row['size_bytes'])

    gid_of, gids = {}, {}
    with open(os.path.join(S, 'duplicates.csv'), encoding='utf-8-sig', newline='') as fh:
        for row in csv.DictReader(fh):
            p = os.path.join(row['folder'], row['filename'])
            if p in files:
                gid_of[p] = gids.setdefault(row['group'], len(gids))

    # where each quarantined file came from, from the executor's move logs
    quar_info, qinfo = [], {}
    for log in sorted(glob.glob(os.path.join(S, 'dedupe_moves_*.csv'))):
        with open(log, encoding='utf-8-sig', newline='') as fh:
            for row in csv.DictReader(fh):
                qinfo[row['quarantine'].lower()] = len(quar_info)
                quar_info.append([row['original'], row['kept_copy'], row['moved_at']])

    drives = []
    for letter in sorted({p[0] for p in files}):
        tree = {'d': {}, 'f': []}
        for p, size in files.items():
            if p[0] != letter:
                continue
            parts = p.split('\\')[1:]
            t = tree
            for part in parts[:-1]:
                t = t['d'].setdefault(part, {'d': {}, 'f': []})
            t['f'].append((parts[-1], size, gid_of.get(p, -1)))
        root = letter + ':\\'
        du = shutil.disk_usage(root) if os.path.exists(root) else None
        qn = qb = 0  # files waiting in the de-dup quarantine: shown as their own (hatched) folder
        qroot = root + '_dupes_quarantine'
        for dp, _, fns in os.walk('\\\\?\\' + qroot):
            for fn in fns:
                fp = os.path.join(dp, fn)[4:]  # drop the \\?\ prefix
                try:
                    size = os.path.getsize('\\\\?\\' + fp)
                except OSError:
                    continue
                qb += size; qn += 1
                t = tree
                for part in fp.split('\\')[1:-1]:
                    t = t['d'].setdefault(part, {'d': {}, 'f': []})
                t['f'].append((fn, size, -1, qinfo.get(fp.lower(), -2)))
        drives.append({'id': letter, 'label': volume_label(root), 'capacity': du.total if du else 0,
                       'free': du.free if du else 0, 'quarantineFiles': qn, 'quarantineBytes': qb,
                       'tree': to_json(tree, letter + ':')})

    data = {'generated': time.strftime('%Y-%m-%d', time.localtime(os.path.getmtime(os.path.join(S, 'duplicates.csv')))),
            'minSize': MIN_MB * 1024 * 1024, 'drives': drives, 'quarantine': quar_info}
    out = os.path.join(S, 'storage_map.html')
    size = render(data, out)
    print(f'{len(files):,} files, {len(gid_of):,} in duplicate sets, {len(gids):,} sets -> {out} ({size/1e6:.1f} MB)')


if __name__ == '__main__':
    main()
