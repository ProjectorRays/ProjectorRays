"""Stand-in for the projectorrays executable, used by the harness unit tests.

Usage: stub_projectorrays.py <decompile|version> <input> [-o <folder>] [...]
The input file is JSON: {"exit": 0, "version": "...", "stderr": "...",
"crlf": false, "scripts": {"<cast>/<script file>": "<text>"}}. Optionally
"scripts_by_syntax": {"<syntax or default>": {...}} replaces "scripts" for the
--syntax value given (or "default" when absent).
"""

import json
import os
import signal
import sys
from pathlib import Path


def main(argv):
    command, input_path = argv[1], argv[2]
    with open(input_path, encoding="utf-8") as f:
        spec = json.load(f)

    if command == "version":
        sys.stdout.write(spec.get("version", "") + "\n")
        return 0

    out = argv[argv.index("-o") + 1]
    newline = "\r\n" if spec.get("crlf") else "\n"
    root = Path(out) / Path(input_path).stem / "casts"
    syntax = argv[argv.index("--syntax") + 1] if "--syntax" in argv else "default"
    scripts = spec.get("scripts", {})
    scripts = spec.get("scripts_by_syntax", {}).get(syntax, scripts)
    for rel, text in scripts.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as f:
            f.write(text.replace("\n", newline).encode("utf-8"))

    stderr = spec.get("stderr", "").replace("{input}", input_path).replace("{output}", out)
    sys.stderr.write(stderr)
    sys.stderr.flush()
    sys.stdout.write("Decompiled %s\n" % input_path)
    sys.stdout.flush()

    code = spec.get("exit", 0)
    if code < 0:
        if os.name == "nt":
            return 3
        os.kill(os.getpid(), signal.SIGABRT)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
