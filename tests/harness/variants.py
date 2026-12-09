"""Variant folder names: d<version>-<platform>-<syntax>."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List

VERSIONS = ("d4", "d4.0.4", "d5", "d6", "d6.5", "d7", "d8", "d8.5", "d9", "d10", "d11", "d11.5", "d12")
PLATFORMS = ("win", "mac")
SYNTAXES = ("verbose", "dot")

# (version, platform) pairs no Director build can make, so a case never has
# them. Keep in step with NO_BUILD in Alchemist's alchemist/targets.py: both
# Windows D4 releases save 4.0.4 movies.
NO_BUILD = {("d4", "win")}


@dataclass(frozen=True)
class Variant:
    version: str
    platform: str
    syntax: str


def version_index(version: str) -> int:
    try:
        return VERSIONS.index(version)
    except ValueError:
        raise ValueError("unknown version %r" % version) from None


def parse_variant(name: str) -> Variant:
    parts = name.split("-")
    if len(parts) != 3:
        raise ValueError(
            "malformed variant %r: expected <version>-<platform>-<syntax>" % name)
    version, platform, syntax = parts
    index = version_index(version)
    if platform not in PLATFORMS:
        raise ValueError("unknown platform %r in variant %r" % (platform, name))
    if syntax not in SYNTAXES:
        raise ValueError("unknown syntax %r in variant %r" % (syntax, name))
    if syntax == "dot" and index < version_index("d7"):
        raise ValueError("dot syntax is not available before d7: %r" % name)
    return Variant(version, platform, syntax)


def case_variants(vmin: str, vmax: str, syntaxes: Iterable[str]) -> List[str]:
    """The variant folders a case with these versions and syntaxes should have.

    In version, then platform, then SYNTAXES order; dot only from d7, and no
    NO_BUILD pair.
    """
    lo, hi = version_index(vmin), version_index(vmax)
    wanted = [s for s in SYNTAXES if s in set(syntaxes)]
    names = []
    for index in range(lo, hi + 1):
        version = VERSIONS[index]
        for platform in PLATFORMS:
            if (version, platform) in NO_BUILD:
                continue
            for syntax in wanted:
                if syntax == "dot" and index < version_index("d7"):
                    continue
                names.append("%s-%s-%s" % (version, platform, syntax))
    return names
