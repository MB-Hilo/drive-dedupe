# Contributing

Issues and pull requests are welcome. Ground rules that keep this safe for people's only copies of their photos:

1. **Nothing that deletes.** Changes to files are same-drive moves into `_dupes_quarantine`, logged so they can be undone.
2. **Scanning and planning stay read-only.** Only `dedupe_execute.py execute` and `undo` may move files, and only after a verify pass that re-hashes both copies.
3. **Standard library only**, unless there's a strong reason (discuss in an issue first).
4. **Never commit real scan output.** Use `examples/make_demo.py` or other synthetic data in tests, screenshots and bug reports. Redact paths when you report a bug.

Good first contributions: macOS/Linux support (replace the Win32 calls), tests for the planner rules against synthetic
`duplicates.csv` files, and converters for other duplicate finders' output.
