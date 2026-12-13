#!/usr/bin/env python3
"""Check that every LingoDec opcode appears in some approved .lasm dump.

Prints "unseen <name>" for each opcode no dump uses, "unknown <name> in <file>"
for each name the decompiler printed that isn't a known opcode, then a total.
Opcodes listed in the corpus's opcodes.json as unreachable print
"unreachable <name>: <reason>" instead of "unseen". A listed name that isn't an
opcode prints "unknown-unreachable <name>", and a listed opcode some dump uses
prints "seen-unreachable <name>". Exits 0 when every opcode is seen or listed
and nothing is unknown or stale, 1 otherwise, and 2 when there are no dumps,
the opcode names can't be read, or opcodes.json is invalid.
"""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from harness.opcodes import load_unreachable, opcode_names, scan_lasm  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE / "data",
                        help="folder containing cases/ (default: tests/data)")
    parser.add_argument("--names", type=Path,
                        default=HERE.parent / "src" / "lingodec" / "names.cpp",
                        help="the file defining the opcode names (default: src/lingodec/names.cpp)")
    args = parser.parse_args(argv)

    try:
        names = opcode_names(args.names)
    except (OSError, ValueError) as e:
        print("cannot read the opcode names: %s" % e)
        return 2
    try:
        unreachable = load_unreachable(args.root)
    except (OSError, ValueError) as e:
        print("cannot read opcodes.json: %s" % e)
        return 2
    found = scan_lasm(args.root)
    if not found:
        cases = args.root / "cases"
        if any(cases.glob("*/expected/**/*.lasm")):
            print("no instructions in the .lasm files in %s" % cases)
        else:
            print("no .lasm files in %s: is the test-corpus submodule checked out?"
                  % cases)
        return 2

    known = set(names)
    missing = [name for name in names if name not in found]
    unseen = [name for name in missing if name not in unreachable]
    listed = [name for name in missing if name in unreachable]
    unknown = sorted(name for name in found if name not in known)
    unknown_listed = sorted(name for name in unreachable if name not in known)
    seen_listed = sorted(name for name in unreachable if name in found)
    for name in unseen:
        print("unseen %s" % name)
    for name in listed:
        print("unreachable %s: %s" % (name, unreachable[name]))
    for name in unknown:
        print("unknown %s in %s"
              % (name, found[name][0].relative_to(args.root).as_posix()))
    for name in unknown_listed:
        print("unknown-unreachable %s" % name)
    for name in seen_listed:
        print("seen-unreachable %s" % name)
    print("%d opcodes, %d seen, %d unreachable"
          % (len(names), len(names) - len(missing), len(listed)))
    return 1 if unseen or unknown or unknown_listed or seen_listed else 0


if __name__ == "__main__":
    sys.exit(main())
