"""Produce, compare and store decompiler output snapshots."""

from __future__ import annotations

import difflib
import locale
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

Snapshot = Dict[str, bytes]


class DecompileError(Exception):
    def __init__(self, returncode: int, stderr: str):
        super().__init__("decompiler exited with %d: %s" % (returncode, stderr))
        self.returncode = returncode
        self.stderr = stderr


class NoApprovedOutput(Exception):
    def __init__(self, expected_dir: Path):
        super().__init__("no approved output at %s" % expected_dir)
        self.expected_dir = expected_dir


@dataclass
class Difference:
    kind: str  # "missing" | "extra" | "changed"
    path: str
    diff: str = ""


def normalize_newlines(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def _run(args: List[str]) -> "subprocess.CompletedProcess[bytes]":
    result = subprocess.run(args, capture_output=True)
    if result.returncode != 0:
        raise DecompileError(result.returncode,
                             result.stderr.decode("utf-8", errors="replace"))
    return result


def _encoded_needles(text: str) -> List[bytes]:
    """The path as bytes in each encoding the decompiler may write it in.

    ProjectorRays writes paths as UTF-8 on every platform, because libstdc++
    converts paths to UTF-8. The locale's and stderr's encodings are tried too
    because a Python program, such as the test stub, writes to a pipe on
    Windows in the ANSI code page (for example cp1252), not UTF-8.
    """
    names = ("utf-8", locale.getpreferredencoding(False),
             getattr(sys.stderr, "encoding", None))
    found: List[bytes] = []
    for name in names:
        if not name:
            continue
        try:
            encoded = text.encode(name)
        except (UnicodeEncodeError, LookupError):
            continue
        if encoded not in found:
            found.append(encoded)
    return found


def produce_snapshot(command: List[str], input_path: Path,
                     syntax: Optional[str] = None) -> Snapshot:
    with tempfile.TemporaryDirectory() as tmp:
        decompile_args = ["decompile", str(input_path), "-o", tmp,
                          "--dump-scripts"]
        if syntax is not None:
            decompile_args += ["--syntax", syntax]
        decompile = _run(command + decompile_args)
        version = _run(command + ["version", str(input_path)])

        snapshot: Snapshot = {"version.txt": normalize_newlines(version.stdout)}

        casts = Path(tmp) / Path(input_path).stem / "casts"
        if casts.is_dir():
            for path in sorted(casts.rglob("*")):
                if path.is_file():
                    rel = "casts/" + path.relative_to(casts).as_posix()
                    snapshot[rel] = normalize_newlines(path.read_bytes())

        warnings = normalize_newlines(decompile.stderr)
        for needle, token in sorted(
                [(str(input_path), "<input>"), (tmp, "<output>")],
                key=lambda pair: len(pair[0]), reverse=True):
            for encoded in _encoded_needles(needle):
                warnings = warnings.replace(encoded, token.encode())
        snapshot["warnings.txt"] = warnings.replace(b"\\", b"/")
        return snapshot


def format_diff(path: str, expected: bytes, actual: bytes, max_lines: int = 200) -> str:
    lines = list(difflib.unified_diff(
        expected.decode("latin-1").split("\n"),
        actual.decode("latin-1").split("\n"),
        fromfile="expected/" + path, tofile="actual/" + path, lineterm=""))
    if len(lines) > max_lines:
        extra = len(lines) - max_lines
        lines = lines[:max_lines] + ["... (%d more lines)" % extra]
    return "\n".join(lines)


def _read_expected(expected_dir: Path) -> Snapshot:
    return {p.relative_to(expected_dir).as_posix(): p.read_bytes()
            for p in expected_dir.rglob("*") if p.is_file()}


def compare_snapshot(actual: Snapshot, expected_dir: Path) -> List[Difference]:
    if not expected_dir.is_dir():
        raise NoApprovedOutput(expected_dir)
    expected = _read_expected(expected_dir)
    diffs = []
    for path in sorted(set(expected) | set(actual)):
        if path not in actual:
            diffs.append(Difference("missing", path))
        elif path not in expected:
            diffs.append(Difference("extra", path))
        elif expected[path] != actual[path]:
            diffs.append(Difference("changed", path,
                                    format_diff(path, expected[path], actual[path])))
    return diffs


def write_snapshot(actual: Snapshot, expected_dir: Path) -> None:
    if expected_dir.exists():
        shutil.rmtree(expected_dir)
    for path, data in actual.items():
        target = expected_dir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
