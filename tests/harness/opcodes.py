"""Opcode coverage: which LingoDec opcodes appear in the approved bytecode dumps.

The names come from StandardNames::opcodeNames in src/lingodec/names.cpp, the
same names the decompiler prints in .lasm files. Multi-byte opcodes are folded
to one name whatever their operand width, so widths aren't distinguished.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List

_MAP_START = "opcodeNames = {"
_ENTRY = re.compile(r'\{\s*kOp\w+\s*,\s*"([^"]+)"\s*\}')
_INSTRUCTION = re.compile(r"^\s*\[\s*\d+\]\s+(\S+)", re.MULTILINE)


def opcode_names(names_cpp: Path) -> List[str]:
    """The opcode names in names.cpp's opcodeNames map, in file order."""
    text = Path(names_cpp).read_text(encoding="utf-8")
    start = text.find(_MAP_START)
    if start < 0:
        raise ValueError("%s: no opcodeNames map" % names_cpp)
    end = text.find("};", start)
    names = _ENTRY.findall(text[start:end if end >= 0 else len(text)])
    if not names:
        raise ValueError("%s: the opcodeNames map is empty" % names_cpp)
    return names


def scan_lasm(root: Path) -> Dict[str, List[Path]]:
    """Maps each opcode name in the approved .lasm files to the files it is in."""
    found: Dict[str, set] = {}
    for path in sorted(Path(root).glob("cases/*/expected/**/*.lasm")):
        # latin-1 maps every byte, so strings in any encoding can't break the scan.
        text = path.read_bytes().decode("latin-1")
        for name in set(_INSTRUCTION.findall(text)):
            found.setdefault(name, set()).add(path)
    return {name: sorted(paths) for name, paths in found.items()}


def load_unreachable(root: Path) -> Dict[str, str]:
    """Reads <root>/opcodes.json: the opcodes no compiler output produces.

    The file is {"unreachable": {"<name>": "<reason>"}}. Returns {} when it
    is absent, and raises ValueError when it isn't that shape or a reason
    is empty.
    """
    path = Path(root) / "opcodes.json"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError("%s: %s" % (path, e)) from e
    listed = data.get("unreachable") if isinstance(data, dict) else None
    if not isinstance(listed, dict):
        raise ValueError('%s: expected {"unreachable": {name: reason}}' % path)
    for name, reason in listed.items():
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("%s: %s needs a reason" % (path, name))
    return dict(listed)
