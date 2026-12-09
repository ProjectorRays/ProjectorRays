#!/usr/bin/env python3
"""Report approved decompiler output that differs from the authored source.

This is a report, not a test: it exits 0 unless a case is invalid (exit 2).
"""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from harness.casefmt import validate_case  # noqa: E402
from harness.sourcematch import check_case  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE / "data",
                        help="folder containing cases/ (default: tests/data)")
    parser.add_argument("--filter", metavar="SUBSTR",
                        help="only cases/variants/inputs whose name contains SUBSTR")
    parser.add_argument("--diff", action="store_true",
                        help="print the unified diff under each mismatch")
    args = parser.parse_args(argv)

    cases = args.root / "cases"
    case_dirs = sorted(p for p in cases.iterdir() if p.is_dir()) if cases.is_dir() else []
    errors = [e for d in case_dirs for e in validate_case(d)]
    if errors:
        for error in errors:
            print(error)
        return 2

    counts = {"match": 0, "differs": 0, "missing": 0, "unmatched": 0,
              "no-source": 0}
    for case_dir in case_dirs:
        for r in check_case(case_dir):
            name = "%s/%s/%s" % (r.case, r.variant, r.input)
            if args.filter and args.filter not in name:
                continue
            counts[r.status] += 1
            if r.status != "match":
                if r.status == "unmatched":
                    print("%s %s" % (r.status, name))
                else:
                    print("%s %s %s #%d" % (r.status, name, r.cast, r.number))
                if args.diff and r.diff:
                    print(r.diff, end="" if r.diff.endswith("\n") else "\n")
    print("%d match, %d differ, %d missing, %d unmatched, %d no-source"
          % (counts["match"], counts["differs"], counts["missing"],
             counts["unmatched"], counts["no-source"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
