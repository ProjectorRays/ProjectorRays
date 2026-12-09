#!/usr/bin/env python3
"""Check the feature inventory: its format, and that every form is covered."""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from harness.inventory import check_inventory, coverage, load_inventory  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE / "data",
                        help="folder containing inventory/ and cases/ (default: tests/data)")
    parser.add_argument("--check-format", action="store_true",
                        help="check the inventory format only, not coverage")
    args = parser.parse_args(argv)

    errors = check_inventory(args.root)
    for error in errors:
        print(error)
    if errors or args.check_format:
        return 1 if errors else 0
    forms = load_inventory(args.root)
    lines = coverage(args.root)
    for line in lines:
        print(line)
    uncovered = sum(1 for l in lines if l.startswith("uncovered"))
    print("%d forms, %d covered" % (len(forms), len(forms) - uncovered))
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main())
