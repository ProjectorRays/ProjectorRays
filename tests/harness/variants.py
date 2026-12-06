"""Variant folder names: d<version>-<platform>-<syntax>."""

from __future__ import annotations

from dataclasses import dataclass

VERSIONS = ("d4", "d4.0.4", "d5", "d6", "d6.5", "d7", "d8", "d8.5", "d9", "d10", "d11", "d11.5", "d12")
PLATFORMS = ("win", "mac")
SYNTAXES = ("verbose", "dot")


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
