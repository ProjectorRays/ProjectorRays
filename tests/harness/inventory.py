"""Feature inventory (inventory/<area>.json) and the coverage check.

Each entry lists the forms a construct, command, function, ... can take. A form
is covered when a case member of the form's script type names it in "covers",
and the case spans the form's versions and has the verbose syntax (and the dot
syntax, when the form reaches d7).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from .casefmt import MEMBER_TYPES
from .variants import version_index

KINDS = ("construct", "keyword", "command", "function", "property", "event",
         "constant", "operator")
D7 = version_index("d7")

_FILE_FIELDS = {"area", "entries"}
_ENTRY_FIELDS = {"name", "kind", "versions", "note", "forms"}
_FORM_FIELDS = {"id", "verbose", "dot", "canonical_verbose", "canonical_dot",
                "versions", "script_type"}


@dataclass
class Form:
    area: str
    entry: str
    id: str
    kind: str
    min: int
    max: int
    verbose: str
    dot: Optional[str]
    canonical_verbose: object
    canonical_dot: object
    script_type: str

    @property
    def key(self) -> str:
        return "%s/%s/%s" % (self.area, self.entry, self.id)


def _nonempty(value) -> bool:
    return isinstance(value, str) and value != ""


def _range(data, default, where, err):
    """Returns (min_index, max_index), filling absent bounds from default."""
    versions = data.get("versions") if data is not None else None
    if versions is None:
        return default
    if not isinstance(versions, dict):
        err("%s: versions must be an object with min and max" % where)
        return None
    unknown = set(versions) - {"min", "max"}
    if unknown:
        err("%s: unknown field(s) in versions: %s" % (where, ", ".join(sorted(unknown))))
    out = []
    for i, key in enumerate(("min", "max")):
        if key not in versions and default is not None:
            out.append(default[i])
            continue
        try:
            out.append(version_index(versions.get(key)))
        except ValueError:
            err("%s: versions.%s is not a known version: %r"
                % (where, key, versions.get(key)))
    if len(out) != 2:
        return None
    if out[0] > out[1]:
        err("%s: versions.min is after versions.max" % where)
        return None
    return out[0], out[1]


def _check_canonical(form, field, bounds, where, err):
    value = form[field]
    if isinstance(value, str):
        if value == "":
            err("%s: %s must be a non-empty string or object" % (where, field))
        return
    if not isinstance(value, dict) or not value:
        err("%s: %s must be a non-empty string or object" % (where, field))
        return
    for key, text in value.items():
        try:
            index = version_index(key)
        except ValueError:
            err("%s: %s key %r is not a known version" % (where, field, key))
            continue
        if bounds is not None and not bounds[0] <= index <= bounds[1]:
            err("%s: %s key %r is outside the form's versions" % (where, field, key))
        if not _nonempty(text):
            err("%s: %s.%s must be a non-empty string" % (where, field, key))


def _check_form(form, where, entry_bounds, ids, err):
    if not isinstance(form, dict):
        err("%s must be an object" % where)
        return
    for key in sorted(set(form) - _FORM_FIELDS):
        err("%s: unknown field %r" % (where, key))
    fid = form.get("id")
    if not _nonempty(fid):
        err("%s: id must be a non-empty string" % where)
    elif "/" in fid:
        err("%s: id %r must not contain /, which separates a covers key" % (where, fid))
    elif fid in ids:
        err("%s: duplicate form id %r" % (where, fid))
    else:
        ids.add(fid)
    bounds = _range(form, entry_bounds, where, err)
    if bounds is not None and entry_bounds is not None and \
            not (entry_bounds[0] <= bounds[0] and bounds[1] <= entry_bounds[1]):
        err("%s: form versions are outside the entry's versions" % where)
    if not _nonempty(form.get("verbose")):
        err("%s: verbose must be a non-empty string" % where)
    reaches_dot = bounds is not None and bounds[1] >= D7
    if "dot" in form:
        if not _nonempty(form["dot"]):
            err("%s: dot must be a non-empty string" % where)
        elif bounds is not None and not reaches_dot:
            err("%s: dot must be absent when the form ends before d7" % where)
    elif reaches_dot:
        err("%s: dot is required when the form reaches d7" % where)
    for field in ("canonical_verbose", "canonical_dot"):
        if field in form:
            _check_canonical(form, field, bounds, where, err)
    if "canonical_dot" in form and "dot" not in form:
        err("%s: canonical_dot needs dot" % where)
    if form.get("script_type", "movie") not in MEMBER_TYPES:
        err("%s: script_type must be one of %s" % (where, ", ".join(MEMBER_TYPES)))


def _load_files(root: Path, errors: List[str]):
    """Yields (file name, data) for each readable inventory file."""
    folder = Path(root) / "inventory"
    if not folder.is_dir():
        errors.append("inventory/: no such folder in %s" % root)
        return
    for path in sorted(folder.glob("*.json")):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            errors.append("%s: not readable JSON: %s" % (path.name, e))
            continue
        yield path, data


def _walk(root: Path, errors: List[str]) -> List[Form]:
    """Checks every inventory file, appends problems to errors, returns forms."""
    forms: List[Form] = []
    keys = set()
    for path, data in _load_files(root, errors):
        def err(message, name=path.name):
            errors.append("%s: %s" % (name, message))
        if not isinstance(data, dict):
            err("must contain a JSON object")
            continue
        for key in sorted(set(data) - _FILE_FIELDS):
            err("unknown field %r" % key)
        area = data.get("area")
        if not _nonempty(area):
            err("area must be a non-empty string")
            area = path.stem
        elif area != path.stem:
            err("area %r does not match the file name" % area)
        entries = data.get("entries")
        if not isinstance(entries, list):
            err("entries must be a list")
            continue
        for i, entry in enumerate(entries):
            where = "entries[%d]" % i
            if not isinstance(entry, dict):
                err("%s must be an object" % where)
                continue
            for key in sorted(set(entry) - _ENTRY_FIELDS):
                err("%s: unknown field %r" % (where, key))
            name = entry.get("name")
            if not _nonempty(name):
                err("%s: name must be a non-empty string" % where)
                name = "?"
            else:
                where = "%s (%s)" % (where, name)
            kind = entry.get("kind")
            if kind not in KINDS:
                err("%s: kind must be one of %s" % (where, ", ".join(KINDS)))
            if not isinstance(entry.get("versions"), dict):
                err("%s: versions must be an object with min and max" % where)
                bounds = None
            else:
                bounds = _range(entry, None, where, err)
            if "note" in entry and not isinstance(entry["note"], str):
                err("%s: note must be a string" % where)
            entry_forms = entry.get("forms")
            if not isinstance(entry_forms, list) or not entry_forms:
                err("%s: forms must be a non-empty list" % where)
                continue
            ids = set()
            for j, form in enumerate(entry_forms):
                fwhere = "%s.forms[%d]" % (where, j)
                before = len(errors)
                _check_form(form, fwhere, bounds, ids, err)
                if len(errors) != before or bounds is None or not isinstance(name, str):
                    continue
                fb = _range(form, bounds, fwhere, lambda m: None)
                key = "%s/%s/%s" % (area, name, form["id"])
                if key in keys:
                    err("%s: duplicate form key %s" % (fwhere, key))
                    continue
                keys.add(key)
                forms.append(Form(
                    area, name, form["id"], kind, fb[0], fb[1], form["verbose"],
                    form.get("dot"), form.get("canonical_verbose"),
                    form.get("canonical_dot"), form.get("script_type", "movie")))
    return forms


def check_inventory(root: Path) -> List[str]:
    errors: List[str] = []
    _walk(root, errors)
    return errors


def load_inventory(root: Path) -> List[Form]:
    """The forms of every inventory file; invalid ones are left out."""
    return _walk(root, [])


def _case_covers(root: Path):
    """Yields (case name, covers key, (min, max), syntaxes, member type) for
    each link."""
    cases = Path(root) / "cases"
    if not cases.is_dir():
        return
    for case_dir in sorted(p for p in cases.iterdir() if p.is_dir()):
        try:
            with open(case_dir / "case.json", encoding="utf-8") as f:
                data = json.load(f)
            bounds = (version_index(data["versions"]["min"]),
                      version_index(data["versions"]["max"]))
            syntaxes = set(data["syntaxes"])
            casts = data["casts"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        for cast in casts if isinstance(casts, list) else []:
            for member in cast.get("members", []) if isinstance(cast, dict) else []:
                covers = member.get("covers") if isinstance(member, dict) else None
                for key in covers if isinstance(covers, list) else []:
                    if isinstance(key, str):
                        yield case_dir.name, key, bounds, syntaxes, member.get("type")


def covers_form(form: Form, bounds, syntaxes, member_type) -> bool:
    """Whether a covers link from a case with these bounds, syntaxes and
    member type covers the form."""
    return bounds[0] <= form.min and form.max <= bounds[1] and \
        "verbose" in syntaxes and ("dot" in syntaxes or form.max < D7) and \
        member_type == form.script_type


def coverage(root: Path) -> List[str]:
    """One line per uncovered form, and per covers key that names no form."""
    forms = load_inventory(root)
    by_key = {f.key: f for f in forms}
    covered = set()
    lines: List[str] = []
    for case, key, bounds, syntaxes, member_type in _case_covers(root):
        form = by_key.get(key)
        if form is None:
            lines.append("unknown covers key %s in case %s" % (key, case))
            continue
        if covers_form(form, bounds, syntaxes, member_type):
            covered.add(key)
    for form in forms:
        if form.key not in covered:
            lines.append("uncovered %s" % form.key)
    return lines
