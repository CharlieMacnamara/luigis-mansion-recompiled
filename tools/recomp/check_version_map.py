#!/usr/bin/env python3
"""Check the generated version-address tables against the VA() literals in src/ (version.h,
docs/SETUP.md "Version-aware code").

    python tools/recomp/check_version_map.py [--root DIR]

gen_version_map.py writes src/recomp/version_addrs.inc (USA -> Europe) and
version_addrs_jp.inc (USA -> Japan) from every `VA(0x...)` in src/recomp and src/port. Adding a
VA() without re-running it leaves a lookup that returns 0 and logs at run time; this catches
that at review time, with no game data.

Exits 1 when an address used in src/ has no row in either table; rows with no user are listed
but do not fail (an address can be in the table with its last use removed).
Exit 2 when a table or src/ cannot be read.
"""
import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VA_RE = re.compile(r"\bVA\(\s*0x([0-9A-Fa-f]{8})u?\s*\)")
# One generated row: {0x8000BB98u, 0x8000CA14u},  // ...
ROW_RE = re.compile(r"\{\s*0x([0-9A-Fa-f]{8})u?\s*,\s*0x([0-9A-Fa-f]{8})u?\s*\}")
TABLES = (("PAL", "version_addrs.inc", "GLMP01"), ("JP", "version_addrs_jp.inc", "GLMJ01"))


def used_addresses(root: Path):
    """USA address -> sorted source files that use it, for every VA(0x...) literal in src/."""
    used = {}
    try:
        files = sorted(p for p in (root / "src").rglob("*") if p.suffix in (".cpp", ".h", ".inc"))
    except OSError as e:
        print(f"version map: cannot walk {root / 'src'}: {e}", file=sys.stderr)
        return None
    for p in files:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            print(f"version map: cannot read {p}: {e}", file=sys.stderr)
            return None
        for m in VA_RE.finditer(text):
            used.setdefault(int(m[1], 16), set()).add(str(p.relative_to(root)))
    return used


def table_rows(path: Path):
    rows = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as e:
        print(f"version map: cannot read {path}: {e}", file=sys.stderr)
        return None
    for n, line in enumerate(lines, 1):
        m = ROW_RE.search(line)
        if m:
            rows.append((int(m[1], 16), int(m[2], 16), n))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=ROOT, help="repository root (default: this checkout)")
    a = ap.parse_args()
    used = used_addresses(a.root)
    if used is None:
        return 2
    if not used:
        print(f"version map: no VA(0x...) literals under {a.root / 'src'}", file=sys.stderr)
        return 2

    missing = 0
    print(f"version map: {len(used)} VA() address(es) in src/, checked against generated tables")
    for label, name, release in TABLES:
        path = a.root / "src" / "recomp" / name
        rows = table_rows(path)
        if rows is None:
            return 2
        row_addrs = [us for us, _, _ in rows]
        row_set = set(row_addrs)
        no_row = sorted(addr for addr in used if addr not in row_set)
        unused = sorted(addr for addr in row_set if addr not in used)
        dupes = sorted({addr for addr in row_addrs if row_addrs.count(addr) > 1})
        print(f"  {label} ({release}) {path.relative_to(a.root)}: {len(rows)} row(s), "
              f"{len(rows) - len(unused)} used, {len(unused)} unused")
        for addr in no_row:
            where = ", ".join(sorted(used[addr]))
            print(f"    MISSING row for 0x{addr:08X} (used in {where})")
        if no_row:
            missing += len(no_row)
        for addr in unused:
            print(f"    row with no VA() user: 0x{addr:08X}")
        for addr in dupes:
            print(f"    duplicate row: 0x{addr:08X}")

    print("  checks: every VA() in src/ has a row in both tables; unused rows listed")
    if missing:
        print(f"  verdict: FAIL ({missing} missing row(s)); re-run tools/recomp/gen_version_map.py")
        return 1
    print("  verdict: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
