#!/usr/bin/env python3
"""Write generated cases for the inventory forms no hand-written case covers."""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from harness.generate import (  # noqa: E402
    existing_members, hand_written_covers, plan_cases, stale_cases, write_cases)
from harness.inventory import check_inventory, load_inventory  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE / "data",
                        help="folder containing inventory/ and cases/ (default: tests/data)")
    parser.add_argument("--max-members", type=int, default=150,
                        help="most members per generated case (default: 150)")
    args = parser.parse_args(argv)
    if args.max_members < 1:
        parser.error("--max-members must be at least 1")

    # An invalid form would be left out of load_inventory, and its case removed.
    errors = check_inventory(args.root)
    for error in errors:
        print(error)
    if errors:
        return 1
    forms = load_inventory(args.root)
    specs = plan_cases(forms, args.max_members,
                       hand_written_covers(args.root, forms),
                       existing_members(args.root / "cases"))
    names = {s.name for s in specs}
    changed = write_cases(specs, args.root / "cases")
    for name in changed:
        if name in names:
            print("changed %s: rebuild its movies" % name)
        else:
            print("removed %s" % name)
    for name in stale_cases(specs, args.root / "cases"):
        print("stale %s: no longer generated, but holds files/ or expected/; "
              "delete the folder by hand" % name)
    print("%d cases, %d changed" % (len(specs), len(changed)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
