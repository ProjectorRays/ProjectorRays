#!/usr/bin/env python3
"""Run the ProjectorRays decompiler against the test corpus."""

import argparse
import shlex
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from harness.casefmt import check_cases  # noqa: E402
from harness.discovery import TestInput, find_inputs, run_one  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--projectorrays", metavar="EXE",
                        help="path to the projectorrays executable")
    parser.add_argument("--wrapper", metavar="CMD",
                        help="emulator command placed before EXE (split like a shell)")
    parser.add_argument("--input", metavar="FILE", help="run a single input file")
    parser.add_argument("--root", type=Path,
                        help="folder containing cases/ (default: tests/data)")
    parser.add_argument("--filter", metavar="SUBSTR",
                        help="only run inputs whose name contains SUBSTR")
    parser.add_argument("--regenerate", action="store_true",
                        help="write approved output instead of comparing")
    parser.add_argument("--check-cases", action="store_true",
                        help="check case.json files and exit")
    args = parser.parse_args(argv)
    root = args.root if args.root is not None else HERE / "data"

    if args.check_cases:
        errors = check_cases(root)
        for error in errors:
            print(error)
        if not errors:
            print("ok   all case.json files are valid")
        return 1 if errors else 0

    if not args.projectorrays:
        parser.error("--projectorrays is required unless --check-cases is given")
    command = (shlex.split(args.wrapper) if args.wrapper else []) + [args.projectorrays]

    if args.input:
        if args.filter or args.root is not None:
            parser.error("--filter and --root cannot be used with --input")
        try:
            inputs = [TestInput.from_path(Path(args.input).absolute())]
        except ValueError as e:
            parser.error(str(e))
    else:
        inputs = find_inputs(root)
        if args.filter:
            inputs = [t for t in inputs if args.filter in t.name]
        if not inputs:
            print("no test inputs found")
            return 0

    passed = True
    for test_input in inputs:
        passed = run_one(command, test_input, args.regenerate) and passed
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
