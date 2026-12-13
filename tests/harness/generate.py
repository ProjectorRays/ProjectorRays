"""Generated cases for inventory forms that no hand-written case covers.

Forms are grouped by area and version range into cases named
<area>-<min>-<max>[-<k>], each a movie GEN.dir with one internal cast.
A member holds the forms of one entry and script type, as statements in one
handler. A member keeps its case and number once generated, so adding an entry
changes (and needs rebuilding) only the case it lands in. Output is
deterministic, and only generated cases' case.json and source/ are ever
written or removed. Every case named like a generated one belongs to the
generator, so hand-written cases must not be.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

from .casefmt import _FORBIDDEN_NAME_CHARS
from .inventory import D7, Form, _case_covers, covers_form
from .variants import VERSIONS, version_index

MOVIE = "GEN.dir"
CAST = "Internal"
_VERSION = "(?:%s)" % "|".join(re.escape(v.replace(".", "_")) for v in VERSIONS)
_GENERATED_NAME = re.compile(r".+-%s-%s(?:-(?:[2-9]|[1-9][0-9]+))?" % (_VERSION, _VERSION))


def is_generated(name: str) -> bool:
    """Whether a case name is one the generator makes: <area>-<min>-<max>,
    or that with -<k> for k >= 2."""
    return _GENERATED_NAME.fullmatch(name) is not None


_HANDLERS = {"movie": None, "parent": "on new me", "behavior": "on mouseUp me",
             "member": "on mouseUp me"}


@dataclass
class MemberSpec:
    number: int
    name: str
    type: str
    forms: List[Form]


@dataclass
class CaseSpec:
    name: str
    versions: Tuple[str, str]
    syntaxes: List[str]
    members: List[MemberSpec]


def hand_written_covers(root: Path, forms: Iterable[Form]) -> Set[str]:
    """The keys of the forms that a case not made by the generator covers,
    as coverage() counts it."""
    by_key = {f.key: f for f in forms}
    return {key for case, key, bounds, syntaxes, member_type in _case_covers(root)
            if not is_generated(case) and key in by_key
            and covers_form(by_key[key], bounds, syntaxes, member_type)}


# Old Director versions may truncate or reject longer member names. The source
# report pairs dumps with members by number, so a fallback name is harmless.
MAX_MEMBER_NAME = 31


def _member_name(entry: str, number: int) -> str:
    if len(entry) <= MAX_MEMBER_NAME and \
            all(" " <= c <= "~" and c not in _FORBIDDEN_NAME_CHARS for c in entry):
        return entry
    return "entry%d" % number


def existing_members(cases_dir: Path) -> Dict[str, Tuple[str, int]]:
    """Covers key -> (case, member number) in the generated cases already written."""
    found: Dict[str, Tuple[str, int]] = {}
    cases_dir = Path(cases_dir)
    if not cases_dir.is_dir():
        return found
    for case_dir in sorted(cases_dir.iterdir()):
        if not is_generated(case_dir.name):
            continue
        try:
            with open(case_dir / "case.json", encoding="utf-8") as f:
                members = json.load(f)["casts"][0]["members"]
            for member in members:
                for key in member["covers"]:
                    found.setdefault(key, (case_dir.name, member["number"]))
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            continue
    return found


def _case_index(name: str, base: str) -> Optional[int]:
    """k for a case named base (1) or base-<k> (k >= 2), else None."""
    if name == base:
        return 1
    rest = name[len(base) + 1:] if name.startswith(base + "-") else ""
    return int(rest) if rest.isdigit() and int(rest) >= 2 else None


def plan_cases(forms: List[Form], max_members: int = 40,
               covered: Iterable[str] = (),
               existing: Optional[Dict[str, Tuple[str, int]]] = None
               ) -> List[CaseSpec]:
    """Cases for the forms whose key is not in covered (hand-written covers).

    existing (from existing_members) keeps each member that is still in its
    case's group at its case and number. New members fill the first case with
    room, in entry-name order, after its highest number; a new case is started
    when every case is full.
    """
    if max_members < 1:
        raise ValueError("max_members must be at least 1")
    covered = set(covered)
    existing = existing or {}
    todo = sorted((f for f in forms if f.key not in covered),
                  key=lambda f: (f.area, f.min, f.max, f.entry, f.script_type, f.id))
    specs = []
    for (area, lo, hi), group in groupby(todo, key=lambda f: (f.area, f.min, f.max)):
        scripts = [list(g) for _, g in groupby(group, key=lambda f: (f.entry, f.script_type))]
        versions = (VERSIONS[lo], VERSIONS[hi])
        base = "%s-%s-%s" % (area, versions[0].replace(".", "_"),
                             versions[1].replace(".", "_"))
        syntaxes = ["verbose", "dot"] if hi >= D7 else ["verbose"]
        placed: Dict[int, Dict[int, List[Form]]] = {}  # k -> number -> forms
        new = []
        for script in scripts:
            for form in _by_id(script):
                case, number = existing.get(form.key, (None, None))
                k = _case_index(case, base) if case else None
                if k is not None and number not in placed.setdefault(k, {}):
                    placed[k][number] = script
                    break
            else:
                new.append(script)
        k = 1
        for script in new:
            while len(placed.setdefault(k, {})) >= max_members:
                k += 1
            placed[k][max(placed[k], default=0) + 1] = script
        for k in sorted(placed):
            if not placed[k]:
                continue
            members = [MemberSpec(n, _member_name(s[0].entry, n), s[0].script_type, s)
                       for n, s in sorted(placed[k].items())]
            name = base if k == 1 else "%s-%d" % (base, k)
            specs.append(CaseSpec(name, versions, list(syntaxes), members))
    return specs


def _wrap(texts: List[str], script_type: str, kind: str, number: int) -> str:
    if kind == "event":
        return "\n\n".join(texts) + "\n"
    head = _HANDLERS[script_type] or "on test%d" % number
    lines = [head]
    for text in texts:
        lines += ["  " + line if line else line for line in text.split("\n")]
    if script_type == "parent":
        lines.append("  return me")
    lines.append("end")
    return "\n".join(lines) + "\n"


def _by_id(forms: List[Form]) -> List[Form]:
    return sorted(forms, key=lambda f: f.id)


def render_script(forms: List[Form], syntax: str, script_type: str,
                  number: int = 1) -> str:
    """The script for forms; number names a movie script's handler test<N>."""
    forms = _by_id(forms)
    texts = [f.verbose if syntax == "verbose" else f.dot for f in forms]
    return _wrap(texts, script_type, forms[0].kind, number)


def _canonical_text(form: Form, syntax: str, version: str) -> str:
    value = form.canonical_verbose if syntax == "verbose" else form.canonical_dot
    source = form.verbose if syntax == "verbose" else form.dot
    if isinstance(value, dict):
        index = version_index(version)
        keys = [k for k in value if version_index(k) <= index]
        return value[max(keys, key=version_index)] if keys else source
    return value if value else source


def _canonical_scripts(member: MemberSpec, syntaxes: List[str], first: str):
    """Returns (canonical field, {file name: {syntax: text}}), or (None, {})."""
    forms = _by_id(member.forms)
    values = [v for f in forms for v in (f.canonical_verbose, f.canonical_dot) if v]
    if not values:
        return None, {}
    keys = {first} | {k for v in values if isinstance(v, dict) for k in v}
    renders = []
    for key in sorted(keys, key=version_index):
        render = {s: _wrap([_canonical_text(f, s, key) for f in forms], member.type,
                           forms[0].kind, member.number) for s in syntaxes}
        if not renders or renders[-1][1] != render:
            renders.append((key, render))
    if len(renders) == 1:
        name = "m%d.canonical.ls" % member.number
        return name, {name: renders[0][1]}
    field = {key: "m%d.%s.ls" % (member.number, key) for key, _ in renders}
    return field, {field[key]: render for key, render in renders}


def _case_files(spec: CaseSpec) -> Dict[str, bytes]:
    """Relative path -> content for the case's case.json and source/."""
    files: Dict[str, bytes] = {}
    members = []
    area = spec.members[0].forms[0].area
    for member in spec.members:
        source = "m%d.ls" % member.number
        scripts = {source: {s: render_script(member.forms, s, member.type, member.number)
                            for s in spec.syntaxes}}
        canonical, extra = _canonical_scripts(member, spec.syntaxes, spec.versions[0])
        scripts.update(extra)
        for name, texts in scripts.items():
            for syntax, text in texts.items():
                files["source/%s/%s/%s" % (syntax, CAST, name)] = text.encode("utf-8")
        data = {"number": member.number, "name": member.name, "type": member.type,
                "source": source}
        if canonical is not None:
            data["canonical"] = canonical
        data["covers"] = [f.key for f in _by_id(member.forms)]
        members.append(data)
    case = {
        "description": "Generated by tests/generate_cases.py from inventory/%s.json "
                       "(forms for %s to %s); edit the inventory, not this case"
                       % (area, spec.versions[0], spec.versions[1]),
        "versions": {"min": spec.versions[0], "max": spec.versions[1]},
        "syntaxes": spec.syntaxes,
        "movie": MOVIE,
        "casts": [{"name": CAST, "external": False, "members": members}],
    }
    files["case.json"] = (json.dumps(case, indent=2) + "\n").encode("utf-8")
    return files


def _current_files(case_dir: Path) -> Dict[str, bytes]:
    files = {}
    if (case_dir / "case.json").is_file():
        files["case.json"] = (case_dir / "case.json").read_bytes()
    source = case_dir / "source"
    if source.is_dir():
        for path in sorted(source.rglob("*")):
            if path.is_file():
                files[path.relative_to(case_dir).as_posix()] = path.read_bytes()
    return files


def _remove_generated(case_dir: Path) -> None:
    if (case_dir / "case.json").exists():
        (case_dir / "case.json").unlink()
    if (case_dir / "source").exists():
        shutil.rmtree(case_dir / "source")


def stale_cases(specs: List[CaseSpec], cases_dir: Path) -> List[str]:
    """Generated case folders with no spec, left behind because they hold other files."""
    names = {s.name for s in specs}
    cases_dir = Path(cases_dir)
    if not cases_dir.is_dir():
        return []
    return sorted(p.name for p in cases_dir.iterdir()
                  if p.is_dir() and is_generated(p.name) and p.name not in names)


def write_cases(specs: List[CaseSpec], cases_dir: Path) -> List[str]:
    """Writes each spec's case.json and source/, and removes those of generated
    cases without a spec. Returns the names of the cases that changed."""
    cases_dir = Path(cases_dir)
    changed = []
    for spec in specs:
        case_dir = cases_dir / spec.name
        files = _case_files(spec)
        if _current_files(case_dir) == files:
            continue
        _remove_generated(case_dir)
        for rel, data in files.items():
            path = case_dir / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        changed.append(spec.name)
    for name in stale_cases(specs, cases_dir):
        case_dir = cases_dir / name
        if _current_files(case_dir) or (case_dir / "source").exists():
            _remove_generated(case_dir)
            changed.append(name)
        if not any(case_dir.iterdir()):
            case_dir.rmdir()
    return changed
