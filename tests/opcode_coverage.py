#!/usr/bin/env python3
"""Check that every LingoDec opcode appears in some approved .lasm dump.

Prints "unseen <name>" for each opcode no dump uses, "unknown <name> in <file>"
for each name the decompiler printed that isn't a known opcode, then a total.
Exits 0 when every opcode is seen and none is unknown, 1 otherwise, and 2 when
there are no dumps or the opcode names can't be read.
"""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from harness.opcodes import opcode_names, scan_lasm  # noqa: E402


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
    unseen = [name for name in names if name not in found]
    unknown = sorted(name for name in found if name not in known)
    for name in unseen:
        print("unseen %s" % name)
    for name in unknown:
        print("unknown %s in %s"
              % (name, found[name][0].relative_to(args.root).as_posix()))
    print("%d opcodes, %d seen" % (len(names), len(names) - len(unseen)))
    return 1 if unseen or unknown else 0


if __name__ == "__main__":
    sys.exit(main())
