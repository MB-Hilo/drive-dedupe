"""Build a storage map from made-up data, so you can try the visualization without scanning any drive.

    py examples/make_demo.py [OUT.html]        default: docs/demo.html

Everything here is synthetic: three imaginary drives with photo, video and music folders, a camera
dump that repeats files from the sorted folders (same-drive duplicates), a partial mirror on a
second drive (deliberate backups) and a few files already moved into quarantine. Seeded, so the
output is the same every run. The data shape is documented in docs/DATA_FORMAT.md.
"""
import os, random, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from build_storage_map import render  # noqa: E402

MB, GB, TB = 1 << 20, 1 << 30, 1 << 40
rnd = random.Random(42)


def new_tree():
    return {'d': {}, 'f': []}


def add(tree, path, size, gid, qi=None):
    t = tree
    for part in path.split('\\')[1:-1]:
        t = t['d'].setdefault(part, new_tree())
    t['f'].append((path.split('\\')[-1], size, gid) + (() if qi is None else (qi,)))


def to_json(node, name):
    kids = [to_json(c, n) for n, c in sorted(node['d'].items())]
    kids += [list(f) for f in sorted(node['f'])]
    return [name, kids]


trees = {d: new_tree() for d in 'DEH'}
gid = 0
quarantine = []
sorted_photos = []  # (relative path, size, gid) of photos in sorted folders

# D: the main drive. Sorted photo library by year/event, each file its own duplicate set id.
events = ['Beach trip', 'Birthday', 'Hiking', 'Wedding - friends', 'City weekend', 'Garden', 'Concert']
for year in range(2016, 2025):
    for ev in rnd.sample(events, 3):
        for i in range(rnd.randint(15, 40)):
            rel = f'Photos\\{year}\\{year} {ev}\\IMG_{rnd.randint(1000, 9999)}_{i}.CR3'
            size = rnd.randint(18, 45) * MB
            add(trees['D'], 'D:\\' + rel, size, gid)
            sorted_photos.append((rel, size, gid))
            gid += 1

# D: videos and music, mostly unique
for i in range(60):
    add(trees['D'], f'D:\\Video\\Travel\\GX01_{i:04d}.MP4', rnd.randint(200, 3500) * MB, gid); gid += 1
for i in range(25):
    add(trees['D'], f'D:\\Video\\Projects\\Short film\\Footage\\A001_C{i:03d}.MOV', rnd.randint(800, 6000) * MB, gid); gid += 1
for i in range(120):
    add(trees['D'], f'D:\\Music\\Album {i // 12 + 1}\\Track {i % 12 + 1}.flac', rnd.randint(20, 60) * MB, gid); gid += 1

# D: an unsorted camera dump that repeats ~200 sorted photos (category A: same drive)
for n, (rel, size, g) in enumerate(rnd.sample(sorted_photos, 200)):
    add(trees['D'], f'D:\\DCIM dump\\100CANON\\IMG_{n:04d}.CR3', size, g)

# E: a deliberate mirror of some years of D:\Photos (category B), plus its own unique downloads
for rel, size, g in sorted_photos:
    if rel.split('\\')[1] in ('2016', '2017', '2018', '2019', '2020'):
        add(trees['E'], 'E:\\Backup\\' + rel, size, g)
for i in range(40):
    add(trees['E'], f'E:\\Downloads\\installer_{i}.iso', rnd.randint(500, 4000) * MB, gid); gid += 1

# H: scattered copies (category C) and an old phone backup
for n, (rel, size, g) in enumerate(rnd.sample(sorted_photos, 120)):
    add(trees['H'], f'H:\\old laptop\\Pictures\\export_{n}.CR3', size, g)
for i in range(80):
    add(trees['H'], f'H:\\Phone backup 2021\\VID_{i:04d}.MP4', rnd.randint(30, 900) * MB, gid); gid += 1

# H: files already quarantined; hover them in the map to see where the kept copy is
qtot = 0
for n in range(30):
    rel, size, g = rnd.choice(sorted_photos)
    orig = f'H:\\old laptop\\Pictures (1)\\export_{n}.CR3'
    quarantine.append([orig, f'H:\\old laptop\\Pictures\\export_{n}.CR3', '2026-01-01 12:00:00'])
    add(trees['H'], 'H:\\_dupes_quarantine' + orig[2:], size, -1, len(quarantine) - 1)
    qtot += size


def used(t):
    return sum(f[1] for f in t['f']) + sum(used(c) for c in t['d'].values())


labels = {'D': ('Main 4TB', 4 * TB), 'E': ('Backup 2TB', 2 * TB), 'H': ('Old portable', 1 * TB)}
drives = []
for d, t in trees.items():
    label, cap = labels[d]
    drives.append({'id': d, 'label': label, 'capacity': cap, 'free': max(cap - used(t) - 200 * GB, 0),
                   'quarantineFiles': 30 if d == 'H' else 0, 'quarantineBytes': qtot if d == 'H' else 0,
                   'tree': to_json(t, d + ':')})

data = {'generated': 'demo', 'minSize': 10 * MB, 'drives': drives, 'quarantine': quarantine}
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(root, 'docs', 'demo.html')
os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
print(f'demo map -> {out} ({render(data, out) / 1e6:.1f} MB)')
