import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from harness.snapshot import (
    DecompileError,
    NoApprovedOutput,
    _run,
    compare_snapshot,
    format_diff,
    produce_snapshot,
    write_snapshot,
)
from harness.variants import (
    NO_BUILD, Variant, case_variants, parse_variant, version_index)


class VariantTests(unittest.TestCase):
    def test_parses_valid_variant(self):
        self.assertEqual(parse_variant("d8.5-mac-dot"), Variant("d8.5", "mac", "dot"))

    def test_rejects_unknown_version(self):
        for name in ("d3-win-verbose", "d13-win-verbose"):
            with self.assertRaises(ValueError):
                parse_variant(name)

    def test_rejects_unknown_platform_and_syntax(self):
        for name in ("d5-linux-verbose", "d5-win-lingo"):
            with self.assertRaises(ValueError):
                parse_variant(name)

    def test_rejects_dot_before_d7(self):
        with self.assertRaises(ValueError):
            parse_variant("d6-win-dot")
        with self.assertRaises(ValueError):
            parse_variant("d6.5-win-dot")
        with self.assertRaises(ValueError):
            parse_variant("d4.0.4-mac-dot")
        self.assertEqual(parse_variant("d4.0.4-mac-verbose"),
                         Variant("d4.0.4", "mac", "verbose"))
        self.assertEqual(parse_variant("d7-win-dot"), Variant("d7", "win", "dot"))

    def test_rejects_malformed(self):
        for name in ("d5-win", "d5_win_verbose", ""):
            with self.assertRaises(ValueError):
                parse_variant(name)

    def test_version_order(self):
        self.assertLess(version_index("d4"), version_index("d8.5"))
        self.assertLess(version_index("d4"), version_index("d4.0.4"))
        self.assertLess(version_index("d4.0.4"), version_index("d5"))
        self.assertLess(version_index("d6"), version_index("d6.5"))
        self.assertLess(version_index("d6.5"), version_index("d7"))
        self.assertLess(version_index("d8.5"), version_index("d9"))
        self.assertLess(version_index("d9"), version_index("d12"))

    def test_case_variants(self):
        self.assertEqual(NO_BUILD, {("d4", "win")})
        self.assertEqual(case_variants("d4", "d5", ["verbose"]), [
            "d4-mac-verbose", "d4.0.4-win-verbose", "d4.0.4-mac-verbose",
            "d5-win-verbose", "d5-mac-verbose"])
        self.assertEqual(case_variants("d6.5", "d7", ["verbose", "dot"]), [
            "d6.5-win-verbose", "d6.5-mac-verbose", "d7-win-verbose",
            "d7-win-dot", "d7-mac-verbose", "d7-mac-dot"])
        self.assertEqual(case_variants("d7", "d7", ["dot"]),
                         ["d7-win-dot", "d7-mac-dot"])

    def test_version_index_unknown(self):
        with self.assertRaises(ValueError):
            version_index("d3")


STUB = [sys.executable, str(Path(__file__).parent / "stub_projectorrays.py")]

SCRIPTS = {
    "Internal/MovieScript 1 - init.ls": "on startMovie\n  put 1\nend\n",
    "Internal/MovieScript 1 - init.lasm": "push 1\nret\n",
}


def make_input(directory, name, spec):
    path = Path(directory) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(spec), encoding="utf-8")
    return path


class SyntaxHelper:
    spec = {"version": "8", "scripts_by_syntax": {
        "default": {"Internal/1.ls": "default\n"},
        "dot": {"Internal/1.ls": "dot\n"}}}


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def snapshot(self, spec, name="movie.dir"):
        return produce_snapshot(STUB, make_input(self.tmp, name, spec))

    def test_snapshot_contents(self):
        snap = self.snapshot({"version": "Director 8.5", "scripts": SCRIPTS})
        self.assertEqual(set(snap), {
            "version.txt",
            "warnings.txt",
            "casts/Internal/MovieScript 1 - init.ls",
            "casts/Internal/MovieScript 1 - init.lasm",
        })
        self.assertEqual(snap["version.txt"], b"Director 8.5\n")
        self.assertEqual(snap["warnings.txt"], b"")

    SYNTAX_SPEC = {"version": "7", "scripts_by_syntax": {
        "default": {"Internal/1.ls": "default\n"},
        "verbose": {"Internal/1.ls": "verbose\n"},
        "dot": {"Internal/1.ls": "dot\n"}}}

    def test_syntax_passed_to_decompiler(self):
        path = make_input(self.tmp, "movie.dir", self.SYNTAX_SPEC)
        snap = produce_snapshot(STUB, path, syntax="verbose")
        self.assertEqual(snap["casts/Internal/1.ls"], b"verbose\n")

    def test_no_syntax_when_absent(self):
        path = make_input(self.tmp, "movie.dir", self.SYNTAX_SPEC)
        snap = produce_snapshot(STUB, path, syntax=None)
        self.assertEqual(snap["casts/Internal/1.ls"], b"default\n")

    def test_crlf_normalized(self):
        spec = {"version": "Director 8.5", "scripts": SCRIPTS}
        self.assertEqual(self.snapshot(dict(spec, crlf=True)),
                         self.snapshot(dict(spec, crlf=False)))

    def test_warning_paths_replaced(self):
        spec = {"stderr": 'Could not parse "{input}" into {output}\n'}
        snap = self.snapshot(spec, "My Movie Caf\u00e9/a b.dxr")
        self.assertEqual(snap["warnings.txt"],
                         b'Could not parse "<input>" into <output>\n')

    def test_warning_paths_replaced_in_locale_encoding(self):
        # On Windows the stub, being Python, writes stderr in the ANSI code page
        # (for example cp1252), not UTF-8. ProjectorRays itself writes UTF-8.
        spec = {"stderr": 'Could not parse "{input}" into {output}\n'}
        with mock.patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252"}), \
                mock.patch("locale.getpreferredencoding", return_value="cp1252"):
            path = make_input(self.tmp, "My Movie Caf\u00e9/a b.dxr", spec)
            raw = _run(STUB + ["decompile", str(path), "-o", str(self.tmp)]).stderr
            self.assertIn("Caf\u00e9".encode("cp1252"), raw)
            snap = produce_snapshot(STUB, path)
        self.assertEqual(snap["warnings.txt"],
                         b'Could not parse "<input>" into <output>\n')

    def test_backslashes_normalized(self):
        snap = self.snapshot({"stderr": "C:\\x\\y\n"})
        self.assertEqual(snap["warnings.txt"], b"C:/x/y\n")

    def test_decompile_failure_raises(self):
        with self.assertRaises(DecompileError) as ctx:
            self.snapshot({"exit": 2, "stderr": "boom"})
        self.assertEqual(ctx.exception.returncode, 2)
        self.assertIn("boom", ctx.exception.stderr)

    @unittest.skipIf(os.name == "nt", "no signals on Windows")
    def test_crash_raises(self):
        with self.assertRaises(DecompileError) as ctx:
            self.snapshot({"exit": -1})
        self.assertLess(ctx.exception.returncode, 0)

    def test_compare_identical_is_empty(self):
        snap = {"version.txt": b"x\n", "casts/A/b.ls": b"y\n"}
        write_snapshot(snap, self.tmp / "expected")
        self.assertEqual(compare_snapshot(snap, self.tmp / "expected"), [])

    def test_compare_reports_kinds(self):
        write_snapshot({"a.ls": b"1\n", "b.ls": b"old\n"}, self.tmp / "expected")
        diffs = compare_snapshot({"b.ls": b"new\n", "c.ls": b"3\n"},
                                 self.tmp / "expected")
        self.assertEqual([(d.kind, d.path) for d in diffs],
                         [("missing", "a.ls"), ("changed", "b.ls"), ("extra", "c.ls")])
        lines = diffs[1].diff.splitlines()
        self.assertIn("-old", lines)
        self.assertIn("+new", lines)

    def test_compare_without_expected_raises(self):
        with self.assertRaises(NoApprovedOutput) as ctx:
            compare_snapshot({}, self.tmp / "nope")
        self.assertEqual(ctx.exception.expected_dir, self.tmp / "nope")

    def test_write_removes_stale_files(self):
        d = self.tmp / "expected"
        write_snapshot({"a": b"1", "b": b"2"}, d)
        write_snapshot({"a": b"1"}, d)
        self.assertEqual([p.name for p in d.iterdir()], ["a"])

    def test_format_diff_truncates(self):
        old = b"".join(b"old %d\n" % i for i in range(500))
        new = b"".join(b"new %d\n" % i for i in range(500))
        out = format_diff("f.ls", old, new, max_lines=50)
        lines = out.splitlines()
        self.assertLessEqual(len(lines), 51)
        self.assertTrue(lines[-1].endswith("more lines)"))

    def test_format_diff_does_not_split_on_other_line_breaks(self):
        out = format_diff("f.ls", b"put \x85 a\r b\n", b"put \x85 c\r b\n")
        self.assertIn("-put \x85 a\r b", out.split("\n"))
        self.assertIn("+put \x85 c\r b", out.split("\n"))

    def test_non_utf8_bytes(self):
        snap = {"casts/A/s.ls": b"put \x8e\n"}
        write_snapshot(snap, self.tmp / "expected")
        self.assertEqual(compare_snapshot(snap, self.tmp / "expected"), [])
        diffs = compare_snapshot({"casts/A/s.ls": b"put \x8f\n"}, self.tmp / "expected")
        self.assertEqual(diffs[0].kind, "changed")


if __name__ == "__main__":
    unittest.main()
