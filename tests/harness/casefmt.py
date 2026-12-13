"""Format check for test cases: case.json plus the folder layout."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

from .variants import SYNTAXES, parse_variant, version_index

# Script types. "behavior" is a score script before Director 6, "member" a cast
# member script: a script attached to a non-script member (ProjectorRays dumps
# it as "CastScript"), which the builder attaches to a member of its choice.
MEMBER_TYPES = ("movie", "behavior", "parent", "member")


_FORBIDDEN_NAME_CHARS = set('<>:"/\\|?*')


def _check_ascii_name(value, where, err):
    """Names become file names, written as the movie's raw bytes.

    On Linux non-ASCII bytes would give different file names than on Windows,
    where the Windows build may even fail on them, since libstdc++ decodes
    narrow paths as UTF-8.
    """
    if not isinstance(value, str):
        return
    bad = [c for c in value
           if not (" " <= c <= "~") or c in _FORBIDDEN_NAME_CHARS]
    if bad:
        err("%s: name %r must be printable ASCII without any of < > : \" / \\ | ? *"
            % (where, value))


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_str(value) -> bool:
    return isinstance(value, str) and value != ""


def _check_versions(data, err):
    """Returns (min_index, max_index) or None if unusable."""
    versions = data.get("versions")
    if not isinstance(versions, dict):
        err("versions must be an object with min and max")
        return None
    indices = []
    for key in ("min", "max"):
        try:
            indices.append(version_index(versions.get(key)))
        except ValueError:
            err("versions.%s is not a known version: %r" % (key, versions.get(key)))
    if len(indices) != 2:
        return None
    if indices[0] > indices[1]:
        err("versions.min is after versions.max")
        return None
    return indices[0], indices[1]


def _check_syntaxes(data, bounds, err):
    syntaxes = data.get("syntaxes")
    if not isinstance(syntaxes, list) or not syntaxes:
        err("syntaxes must be a non-empty list")
        return []
    good = []
    for syntax in syntaxes:
        if syntax not in SYNTAXES:
            err("unknown syntax %r in syntaxes" % (syntax,))
        elif syntax in good:
            err("duplicate syntax %r in syntaxes" % syntax)
        else:
            good.append(syntax)
    if "dot" in good and bounds is not None and bounds[1] < version_index("d7"):
        err("dot syntax requires versions.max >= d7")
    if good and "verbose" not in good and bounds is not None and \
            bounds[0] < version_index("d7"):
        err("verbose syntax is required when versions.min is before d7")
    return good


def canonical_file(member, version: str) -> str:
    """The text file holding the member's expected decompiler output.

    Defaults to the source. A string applies to every version; an object maps
    a version to a file that applies from that version up to the next key.
    """
    canonical = member.get("canonical")
    if canonical is None:
        return member["source"]
    if isinstance(canonical, str):
        return canonical
    index = version_index(version)
    best = None
    for key in canonical:
        key_index = version_index(key)
        if key_index <= index and (best is None or key_index > best[0]):
            best = (key_index, canonical[key])
    return best[1] if best else member["source"]


def _canonical_names(member, where, bounds, err):
    """Returns the file names canonical refers to, checking their form."""
    canonical = member["canonical"]
    if isinstance(canonical, str):
        if canonical == "":
            err("%s: canonical must be a non-empty string or object" % where)
            return []
        return [canonical]
    if not isinstance(canonical, dict) or not canonical:
        err("%s: canonical must be a non-empty string or object" % where)
        return []
    names = []
    for key, value in canonical.items():
        try:
            index = version_index(key)
        except ValueError:
            err("%s: canonical key %r is not a known version" % (where, key))
            continue
        if bounds is not None and not bounds[0] <= index <= bounds[1]:
            err("%s: canonical key %r is outside versions.min..max" % (where, key))
        if not _is_str(value):
            err("%s: canonical.%s must be a non-empty string" % (where, key))
        else:
            names.append(value)
    return names


def _check_member(member, where, seen, err):
    if not isinstance(member, dict):
        err("%s must be an object" % where)
        return False
    ok = True
    number = member.get("number")
    if not _is_int(number) or number < 1:
        err("%s: number must be an integer >= 1" % where)
        ok = False
    elif number in seen:
        err("%s: duplicate member number %d" % (where, number))
    else:
        seen.add(number)
    if not isinstance(member.get("name"), str):
        err("%s: name must be a string" % where)
    else:
        _check_ascii_name(member["name"], where, err)
    if member.get("type") not in MEMBER_TYPES:
        err("%s: type must be one of %s" % (where, ", ".join(MEMBER_TYPES)))
    if not _is_str(member.get("source")):
        err("%s: source must be a non-empty string" % where)
        ok = False
    if "covers" in member:
        covers = member["covers"]
        if not isinstance(covers, list) or not covers or \
                not all(_is_str(c) for c in covers):
            err("%s: covers must be a non-empty list of non-empty strings" % where)
    return ok


def _is_utf8(path) -> bool:
    try:
        path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return True


def _check_casts(data, syntaxes, bounds, case_dir, err):
    casts = data.get("casts")
    if not isinstance(casts, list) or not casts:
        err("casts must be a non-empty list")
        return
    names = set()
    internal = 0
    for i, cast in enumerate(casts):
        where = "casts[%d]" % i
        if not isinstance(cast, dict):
            err("%s must be an object" % where)
            continue
        name = cast.get("name")
        if not _is_str(name):
            err("%s: name must be a non-empty string" % where)
            name = None
        elif name in names:
            err("duplicate cast name %r" % name)
        else:
            names.add(name)
        _check_ascii_name(name, where, err)
        if not isinstance(cast.get("external"), bool):
            err("%s: external must be true or false" % where)
        elif not cast["external"]:
            internal += 1
        members = cast.get("members")
        if not isinstance(members, list):
            err("%s: members must be a list" % where)
            continue
        seen = set()
        for j, member in enumerate(members):
            mwhere = "%s.members[%d]" % (where, j)
            ok = _check_member(member, mwhere, seen, err)
            if ok and name is not None:
                files = [member["source"]]
                if "canonical" in member:
                    for f in _canonical_names(member, mwhere, bounds, err):
                        if f not in files:
                            files.append(f)
                for syntax, f in ((s, f) for f in files for s in syntaxes):
                    rel = "source/%s/%s/%s" % (syntax, name, f)
                    if not (case_dir / rel).is_file():
                        err("missing source file %s" % rel)
                    elif not _is_utf8(case_dir / rel):
                        err("source file %s is not UTF-8" % rel)
    movie = data.get("movie")
    if movie is not None and internal == 0:
        err("a case with a movie needs an internal cast (external: false)")
    if movie is None and internal > 0:
        err("a case without a movie cannot have an internal cast")


def _check_variant_folders(case_dir, bounds, syntaxes, err):
    for parent in ("files", "expected"):
        base = case_dir / parent
        if not base.is_dir():
            continue
        for folder in sorted(base.iterdir()):
            if not folder.is_dir():
                continue
            where = "%s/%s" % (parent, folder.name)
            try:
                variant = parse_variant(folder.name)
            except ValueError as e:
                err("%s: %s" % (where, e))
                continue
            index = version_index(variant.version)
            if bounds is not None and not bounds[0] <= index <= bounds[1]:
                err("%s: version is outside versions.min..max" % where)
            if variant.syntax not in syntaxes:
                err("%s: syntax %s is not listed in syntaxes" % (where, variant.syntax))
            if parent == "expected":
                for approved in sorted(folder.iterdir()):
                    if approved.is_dir() and not (
                            case_dir / "files" / folder.name / approved.name).is_file():
                        err("%s/%s: approved output has no matching files/%s/%s"
                            % (where, approved.name, folder.name, approved.name))


def validate_case(case_dir: Path) -> List[str]:
    case_dir = Path(case_dir)
    errors: List[str] = []

    def err(message: str) -> None:
        errors.append("%s: %s" % (case_dir.name, message))

    path = case_dir / "case.json"
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except OSError:
        err("missing or unreadable case.json")
        return errors
    except ValueError as e:
        err("case.json is not valid JSON: %s" % e)
        return errors
    if not isinstance(data, dict):
        err("case.json must contain a JSON object")
        return errors

    if not _is_str(data.get("description")):
        err("description must be a non-empty string")
    movie = data.get("movie")
    if movie is not None and not isinstance(movie, str):
        err("movie must be a string or null")
        data = dict(data, movie=None)
    bounds = _check_versions(data, err)
    syntaxes = _check_syntaxes(data, bounds, err)
    _check_casts(data, syntaxes, bounds, case_dir, err)
    _check_variant_folders(case_dir, bounds, syntaxes, err)
    return errors


def check_cases(root: Path) -> List[str]:
    cases = Path(root) / "cases"
    if not cases.is_dir():
        return []
    errors: List[str] = []
    for case_dir in sorted(cases.iterdir()):
        if case_dir.is_dir():
            errors.extend(validate_case(case_dir))
    return errors
