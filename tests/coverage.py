#!/usr/bin/env python3
"""Check the feature inventory: its format, and that every form is covered.

Exits 0 when every form is covered and every case is built, 1 on an error, a
gap or an unbuilt variant, and 2 when there is no inventory to check.
"""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from harness.casefmt import validate_case  # noqa: E402
from harness.inventory import check_inventory, coverage, load_inventory  # noqa: E402
from harness.sourcematch import unbuilt  # noqa: E402


def unbuilt_lines(root: Path):
    """The source report's unbuilt lines, and the errors of invalid cases."""
    cases = root / "cases"
    lines = []
    for case_dir in sorted(cases.iterdir()) if cases.is_dir() else []:
        if not case_dir.is_dir():
            continue
        errors = validate_case(case_dir)
        if errors:
            lines.extend(errors)
            continue
        for r in unbuilt(case_dir):
            lines.append("unbuilt " + "/".join(p for p in (r.case, r.variant, r.cast) if p))
    return lines


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE / "data",
                        help="folder containing inventory/ and cases/ (default: tests/data)")
    parser.add_argument("--check-format", action="store_true",
                        help="check the inventory format only, not coverage")
    args = parser.parse_args(argv)

    inventory = args.root / "inventory"
    if not inventory.is_dir() or not any(inventory.glob("*.json")):
        print("no inventory files in %s: is the test-corpus submodule checked out?"
              % inventory)
        return 2
    errors = check_inventory(args.root)
    for error in errors:
        print(error)
    if errors or args.check_format:
        return 1 if errors else 0
    forms = load_inventory(args.root)
    if not forms:
        print("no forms in %s" % inventory)
        return 2
    lines = coverage(args.root)
    built = unbuilt_lines(args.root)
    for line in built + lines:
        print(line)
    uncovered = sum(1 for l in lines if l.startswith("uncovered"))
    print("%d forms, %d covered, %d unbuilt"
          % (len(forms), len(forms) - uncovered,
             sum(1 for l in built if l.startswith("unbuilt "))))
    return 1 if lines or built else 0


if __name__ == "__main__":
    sys.exit(main())
