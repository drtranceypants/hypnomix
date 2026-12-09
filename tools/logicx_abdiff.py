#!/usr/bin/env python3
"""List where two .logicx packages differ, record by record: the A/B way to find where a value is kept.

Save a small project (A), change ONE thing in the DAW (a region's gain to -6 dB, a 50 ms fade-in, one automation
point), save it under another name (B), then:

  python tools/logicx_abdiff.py A.logicx B.logicx

Each line is a record (tag, class, group, index, sub, n) and a run of changed payload bytes: its offset, the old and
new bytes, and the 4 bytes at the run's aligned start read as little-endian u32 and float32. Both packages are only
read. Offsets found this way go into import_logic's module docstring with the version that saved the packages.
"""
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hypnomix.project import import_logic


def _word(data, o):
    o -= o % 4
    if len(data) < o + 4:
        return ""
    u, f = struct.unpack_from("<I", data, o)[0], struct.unpack_from("<f", data, o)[0]
    return f"  @0x{o:x}: u32 {u}, f32 {f:.6g}"


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2:
        print(__doc__.strip())
        return 2
    a, b = (Path(x) for x in args)
    ra = {k: r for k, r in import_logic._keyed(import_logic.Reader(a.expanduser().resolve()).recs).items()}
    rb = {k: r for k, r in import_logic._keyed(import_logic.Reader(b.expanduser().resolve()).recs).items()}
    rows = import_logic.ab_diff(a, b)
    for d in rows:
        tag, cls, group, index, sub, n = d["key"]
        head = f"{tag} cls 0x{cls:x} group 0x{group:x} index {index} sub {sub} #{n}"
        if d["offset"] is None:
            print(f"{head}: {d['what']}")
            continue
        print(f"{head}: +0x{d['offset']:x} {d['old'].hex()} -> {d['new'].hex()}"
              f"{_word(ra[d['key']].data, d['offset'])} ->{_word(rb[d['key']].data, d['offset'])}")
    print(f"{len(rows)} difference(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
