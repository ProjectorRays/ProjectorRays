"""Find test inputs and run one input against its approved output."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Union

from .variants import parse_variant
from .snapshot import (
    DecompileError,
    NoApprovedOutput,
    compare_snapshot,
    produce_snapshot,
    write_snapshot,
)

INPUT_EXTENSIONS = (".dir", ".dxr", ".dcr", ".cst", ".cxt", ".cct")


def expected_dir_for(input_path: Path) -> Path:
    """<case>/files/<group>/<file> -> <case>/expected/<group>/<file>."""
    input_path = Path(input_path)
    group_dir = input_path.parent
    files_dir = group_dir.parent
    if files_dir.name != "files":
        raise ValueError("%s is not inside <case>/files/<group>/ (expected layout: <case>/files/<group>/<file>)" % input_path)
    return files_dir.parent / "expected" / group_dir.name / input_path.name


@dataclass(frozen=True)
class TestInput:
    __test__ = False  # not a unittest/pytest test class

    case: str
    group: str
    path: Path

    @property
    def name(self) -> str:
        return "%s/%s/%s" % (self.case, self.group, self.path.name)

    @property
    def syntax(self) -> Optional[str]:
        """The syntax named by the group folder, or None if it isn't a variant."""
        try:
            return parse_variant(self.group).syntax
        except ValueError:
            return None

    @property
    def expected_dir(self) -> Path:
        return expected_dir_for(self.path)

    @classmethod
    def from_path(cls, path: Path) -> "TestInput":
        path = Path(path)
        expected_dir_for(path)  # validates the layout
        return cls(path.parent.parent.parent.name, path.parent.name, path)


def find_inputs(root: Path) -> List[TestInput]:
    found = []
    for path in Path(root).glob("cases/*/files/*/*"):
        if path.is_file() and path.suffix.lower() in INPUT_EXTENSIONS:
            found.append(TestInput.from_path(path))
    return sorted(found, key=lambda t: t.name)


def run_one(command: List[str], test_input: Union[TestInput, Path],
            regenerate: bool) -> bool:
    if not isinstance(test_input, TestInput):
        test_input = TestInput.from_path(test_input)
    name = test_input.name
    try:
        actual = produce_snapshot(command, test_input.path, test_input.syntax)
        if regenerate:
            write_snapshot(actual, test_input.expected_dir)
            print("wrote %s" % name)
            return True
        differences = compare_snapshot(actual, test_input.expected_dir)
    except DecompileError as e:
        print("FAIL %s: projectorrays exited with %d" % (name, e.returncode))
        print(e.stderr.rstrip())
        return False
    except NoApprovedOutput as e:
        print("FAIL %s: no approved output yet. Run with --regenerate, then "
              "review the new files in %s before committing."
              % (name, e.expected_dir))
        return False
    if not differences:
        print("ok   %s" % name)
        return True
    print("FAIL %s:" % name)
    for d in differences:
        print("  %s %s" % (d.kind, d.path))
        if d.kind == "changed":
            print(d.diff)
    return False
