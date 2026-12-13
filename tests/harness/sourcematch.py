"""Compare approved decompiler output with the authored source text."""

from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from .casefmt import canonical_file
from .variants import case_variants, parse_variant, version_index


@dataclass
class Result:
    case: str
    variant: str
    input: str
    cast: str
    number: int
    # "match", "differs", "missing", "unmatched" (input fits no cast),
    # "no-source" (source/canonical file absent), "misplaced" (no dump folder
    # named after the cast; detail lists the folders found), "wrong-type" (the
    # member's dump has another script type; detail is its file name) or
    # "unbuilt" (a declared variant, or a cast's input in it, has no approved
    # output; input is empty)
    status: str
    diff: str = ""
    detail: str = ""


STATUSES = ("match", "differs", "missing", "unmatched", "no-source", "misplaced",
            "wrong-type", "unbuilt")


def script_prefix(member_type: str, version: str) -> str:
    """The dump file prefix ProjectorRays gives a member's script.

    From the script-types case's approved output: a behavior is a score script before D6,
    and so is a parent script in D4.
    """
    index = version_index(version)
    if member_type == "movie":
        return "MovieScript"
    if member_type == "behavior":
        return "ScoreScript" if index < version_index("d6") else "BehaviorScript"
    if member_type == "parent":
        return "ScoreScript" if index < version_index("d5") else "ParentScript"
    if member_type == "member":
        return "CastScript"
    raise ValueError("unknown member type %r" % member_type)


def normalize(text: str) -> str:
    """LF line ends, no trailing whitespace, exactly one final newline."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines) + "\n"


def find_dump(cast_dir: Path, number: int) -> Optional[Path]:
    """The dumped script file for a member number, e.g. MovieScript 3 - x.ls."""
    pattern = re.compile(r"^[A-Za-z]+Script %d( - .*)?\.ls$" % number)
    for path in sorted(Path(cast_dir).glob("*.ls")):
        if pattern.match(path.name):
            return path
    return None


# The cast folder ProjectorRays gives a cast file decompiled on its own: the
# cast's name is only in the movie's cast list, not in the cast file.
EXTERNAL_CAST_DIR = "External"
# Before Director 5 an external cast is a shared cast, a movie of its own
# (SHARED.DIR), so its members dump under the movie's cast folder.
SHARED_CAST_DIR = "Internal"


def _dump_folder(cast: dict, version: str) -> str:
    if not cast.get("external"):
        return cast["name"]
    if version_index(version) < version_index("d5"):
        return SHARED_CAST_DIR
    return EXTERNAL_CAST_DIR


def cast_dump_dir(input_dir: Path, cast_name: str) -> Optional[Path]:
    """The input's dump folder for the cast; it must have the cast's name."""
    named = Path(input_dir) / "casts" / cast_name
    return named if named.is_dir() else None


def _other_cast_dirs(input_dir: Path) -> List[str]:
    casts = Path(input_dir) / "casts"
    if not casts.is_dir():
        return []
    return sorted(p.name for p in casts.iterdir() if p.is_dir())


def _stem(name: str) -> str:
    return Path(name).stem.lower()


def _casts_for_input(data: dict, input_name: str) -> List[dict]:
    """The casts an input's dump holds: every internal cast for the movie, or
    the external cast whose file it is."""
    stem = _stem(input_name)
    movie = data.get("movie")
    casts = data.get("casts") or []
    if movie is not None and stem == _stem(movie):
        return [c for c in casts if not c.get("external")]
    return [c for c in casts
            if c.get("external") and stem == c["name"].lower()][:1]


def _decode(raw: bytes, version: str) -> str:
    """Decodes a dump in the character set its Director version wrote.

    Director stores script text as MacRoman before D11, on Windows too,
    and as UTF-8 from D11.
    """
    utf8 = version_index(version) >= version_index("d11")
    return raw.decode("utf-8" if utf8 else "mac_roman", errors="replace")


def _load(case_dir: Path) -> dict:
    with open(case_dir / "case.json", encoding="utf-8") as f:
        return json.load(f)


def _unbuilt(case_dir: Path, data: dict) -> List[Result]:
    results: List[Result] = []
    variants = case_variants(data["versions"]["min"], data["versions"]["max"],
                             data["syntaxes"])
    casts = [c for c in data.get("casts") or []
             if c.get("external") or data.get("movie") is not None]
    for variant in variants:
        files = case_dir / "files" / variant
        expected = case_dir / "expected" / variant
        if not files.is_dir() or not expected.is_dir():
            results.append(Result(case_dir.name, variant, "", "", 0, "unbuilt"))
            continue
        found = set()
        for idir in expected.iterdir():
            if idir.is_dir():
                found.update(c["name"] for c in _casts_for_input(data, idir.name))
        for cast in casts:
            if cast["name"] not in found:
                results.append(Result(case_dir.name, variant, "", cast["name"],
                                      0, "unbuilt"))
    return results


def unbuilt(case_dir: Path) -> List[Result]:
    """Declared variants with no files/ or expected/ folder, then casts with no
    approved input in a variant: the movie for each internal cast, the cast file
    for an external one. Needs a valid case."""
    case_dir = Path(case_dir)
    return _unbuilt(case_dir, _load(case_dir))


def check_case(case_dir: Path) -> List[Result]:
    """The unbuilt results, then one per member of each approved input."""
    case_dir = Path(case_dir)
    data = _load(case_dir)
    results: List[Result] = _unbuilt(case_dir, data)
    expected = case_dir / "expected"
    if not expected.is_dir():
        return results
    for vdir in sorted(expected.iterdir()):
        if not vdir.is_dir():
            continue
        try:
            variant = parse_variant(vdir.name)
        except ValueError:
            continue
        for idir in sorted(vdir.iterdir()):
            if not idir.is_dir():
                continue
            casts = _casts_for_input(data, idir.name)
            if not casts:
                results.append(Result(case_dir.name, vdir.name, idir.name,
                                      "", 0, "unmatched"))
                continue
            folders = [_dump_folder(c, variant.version) for c in casts]
            for cast, folder in zip(casts, folders):
                results.extend(_check_cast(case_dir, vdir.name, variant, idir,
                                           cast, folder, folders))
    return results


def _check_cast(case_dir: Path, vname: str, variant, idir: Path, cast: dict,
                folder: str, folders: List[str]) -> List[Result]:
    """One result per member of the cast in an input's dump, or one misplaced
    result if its folder is missing and the dump has a folder no cast
    expects."""
    results: List[Result] = []
    dumps = cast_dump_dir(idir, folder)
    others = [d for d in _other_cast_dirs(idir) if d not in folders]
    if dumps is None and others:
        results.append(Result(case_dir.name, vname, idir.name,
                              cast["name"], 0, "misplaced",
                              detail=", ".join(others)))
        return results
    for member in sorted(cast["members"], key=lambda m: m["number"]):
        src = (case_dir / "source" / variant.syntax / cast["name"]
               / canonical_file(member, variant.version))
        make = lambda status, diff="", detail="": Result(  # noqa: E731
            case_dir.name, vname, idir.name, cast["name"],
            member["number"], status, diff, detail)
        dump = find_dump(dumps, member["number"]) if dumps else None
        if dump is None:
            results.append(make("missing"))
            continue
        prefix = script_prefix(member["type"], variant.version)
        if not dump.name.startswith(prefix + " "):
            results.append(make("wrong-type", detail=dump.name))
            continue
        try:
            want = normalize(src.read_bytes().decode("utf-8"))
        except OSError:
            results.append(make("no-source"))
            continue
        got = normalize(_decode(dump.read_bytes(), variant.version))
        if want == got:
            results.append(make("match"))
        else:
            diff = "".join(difflib.unified_diff(
                want.splitlines(True), got.splitlines(True),
                "source/%s" % src.name, "approved/%s" % dump.name))
            results.append(make("differs", diff))
    return results
