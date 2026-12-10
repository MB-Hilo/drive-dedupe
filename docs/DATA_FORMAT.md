# Storage map data format

`build_storage_map.render(data, out)` fills `storage_map.template.html` with one JSON object:

```jsonc
{
  "generated": "2026-12-09",          // shown in the footer
  "minSize": 10485760,                // bytes; files smaller than this were not listed
  "drives": [
    {
      "id": "D",                      // drive letter
      "label": "Main 4TB",            // volume label
      "capacity": 4000000000000,      // bytes
      "free": 1200000000000,          // bytes
      "quarantineFiles": 30,          // files in D:\_dupes_quarantine
      "quarantineBytes": 900000000,
      "tree": ["D:", [ /* children */ ]]
    }
  ],
  "quarantine": [                     // one entry per moved file, indexed from quarantined tree leaves
    ["H:\\old\\a (1).jpg", "H:\\old\\a.jpg", "2026-12-09 18:27:48"]   // [original path, kept copy, moved at]
  ]
}
```

Tree nodes:

| Node | Shape |
|---|---|
| folder | `[name, [child, child, …]]` |
| file | `[name, sizeBytes, setId]`. `setId` is the duplicate-set id, or `-1` if the file is unique. Files with the same `setId` have identical content. Same drive means a duplicate, another drive means a backup. |
| quarantined file | `[name, sizeBytes, -1, quarantineIndex]`, an index into `quarantine`, or `-2` if unknown |

The page derives everything else (duplicate bytes, reclaimable bytes, backed-up / not-backed-up) from `setId`.
