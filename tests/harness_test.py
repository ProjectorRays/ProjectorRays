import json
import os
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
from harness.casefmt import check_cases, validate_case
from harness.variants import Variant, parse_variant, version_index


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
        self.assertEqual(parse_variant("d7-win-dot"), Variant("d7", "win", "dot"))

    def test_rejects_malformed(self):
        for name in ("d5-win", "d5_win_verbose", ""):
            with self.assertRaises(ValueError):
                parse_variant(name)

    def test_version_order(self):
        self.assertLess(version_index("d4"), version_index("d8.5"))
        self.assertLess(version_index("d8.5"), version_index("d9"))
        self.assertLess(version_index("d9"), version_index("d12"))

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


class CaseFormatTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.case = Path(self._tmp.name) / "demo"
        self.data = {
            "description": "demo case",
            "versions": {"min": "d4", "max": "d12"},
            "syntaxes": ["verbose", "dot"],
            "movie": "movie.dir",
            "casts": [{
                "name": "Internal",
                "external": False,
                "members": [{"number": 1, "name": "init", "type": "movie",
                             "source": "init.ls"}],
            }],
        }
        for syntax in ("verbose", "dot"):
            src = self.case / "source" / syntax / "Internal"
            src.mkdir(parents=True)
            (src / "init.ls").write_text("on startMovie\nend\n")
        (self.case / "files" / "d5-win-verbose").mkdir(parents=True)
        (self.case / "files" / "d8-win-dot").mkdir(parents=True)
        self.write_json()

    def write_json(self):
        (self.case / "case.json").write_text(json.dumps(self.data))

    def member(self):
        return self.data["casts"][0]["members"][0]

    def test_valid_case_has_no_errors(self):
        self.assertEqual(validate_case(self.case), [])

    def test_missing_case_json(self):
        (self.case / "case.json").unlink()
        errors = validate_case(self.case)
        self.assertEqual(len(errors), 1)
        self.assertIn("case.json", errors[0])
        self.assertTrue(errors[0].startswith("demo:"))

    def test_invalid_json(self):
        (self.case / "case.json").write_text("{not json")
        errors = validate_case(self.case)
        self.assertEqual(len(errors), 1)
        self.assertIn("case.json", errors[0])

    def test_wrong_field_types_do_not_raise(self):
        for data in ([], {"description": 5, "versions": "x", "syntaxes": 1,
                          "movie": 3, "casts": {}}):
            (self.case / "case.json").write_text(json.dumps(data))
            self.assertTrue(validate_case(self.case))

    def test_missing_source_file(self):
        (self.case / "source" / "dot" / "Internal" / "init.ls").unlink()
        errors = validate_case(self.case)
        self.assertEqual(len(errors), 1)
        self.assertIn("source/dot/Internal/init.ls", errors[0])

    def test_bad_variant_folder(self):
        (self.case / "files" / "d5-linux-verbose").mkdir()
        errors = validate_case(self.case)
        self.assertEqual(len(errors), 1)
        self.assertIn("d5-linux-verbose", errors[0])

    def test_variant_outside_version_range(self):
        self.data["versions"]["max"] = "d6"
        self.write_json()
        errors = validate_case(self.case)
        self.assertTrue(any("d8-win-dot" in e and "outside" in e for e in errors))

    def test_variant_syntax_not_listed(self):
        self.data["syntaxes"] = ["verbose"]
        self.write_json()
        errors = validate_case(self.case)
        self.assertEqual(len(errors), 1)
        self.assertIn("d8-win-dot", errors[0])

    def test_expected_folders_are_checked(self):
        (self.case / "expected" / "d9-mac-verbose").mkdir(parents=True)
        (self.case / "expected" / "bogus").mkdir()
        errors = validate_case(self.case)
        self.assertEqual(len(errors), 1)
        self.assertIn("bogus", errors[0])

    def test_non_ascii_or_forbidden_names(self):
        for name in ("Caf\u00e9", "a/b", "a:b", 'a"b', "a?", "tab\t"):
            self.member()["name"] = name
            self.write_json()
            errors = validate_case(self.case)
            self.assertEqual(len(errors), 1, name)
            self.assertIn("name", errors[0])
        self.member()["name"] = "ok name_1"
        self.data["casts"][0]["name"] = "Caf\u00e9"
        self.write_json()
        self.assertTrue(any("name" in e for e in validate_case(self.case)))

    def test_orphaned_expected_output(self):
        (self.case / "files" / "d5-win-verbose" / "a.dxr").write_text("{}")
        (self.case / "expected" / "d5-win-verbose" / "a.dxr").mkdir(parents=True)
        self.assertEqual(validate_case(self.case), [])
        (self.case / "expected" / "d5-win-verbose" / "gone.dxr").mkdir()
        errors = validate_case(self.case)
        self.assertEqual(len(errors), 1)
        self.assertIn("gone.dxr", errors[0])

    def test_bad_member_type(self):
        self.member()["type"] = "score"
        self.write_json()
        errors = validate_case(self.case)
        self.assertEqual(len(errors), 1)
        self.assertIn("type", errors[0])

    def test_duplicate_member_number(self):
        self.data["casts"][0]["members"].append(
            {"number": 1, "name": "other", "type": "behavior", "source": "init.ls"})
        self.write_json()
        errors = validate_case(self.case)
        self.assertEqual(len(errors), 1)
        self.assertIn("duplicate", errors[0])

    def test_dot_requires_d7(self):
        self.data["versions"]["max"] = "d6"
        self.data["syntaxes"] = ["verbose", "dot"]
        (self.case / "files" / "d8-win-dot").rmdir()
        self.write_json()
        errors = validate_case(self.case)
        self.assertEqual(len(errors), 1)
        self.assertIn("dot", errors[0])

    def test_versions_min_after_max(self):
        self.data["versions"] = {"min": "d8", "max": "d5"}
        self.write_json()
        self.assertTrue(any("min" in e for e in validate_case(self.case)))

    def test_internal_cast_rules(self):
        self.data["casts"][0]["external"] = True
        self.write_json()
        self.assertTrue(any("internal" in e for e in validate_case(self.case)))

    def test_null_movie_allows_no_internal_cast(self):
        self.data["movie"] = None
        self.data["casts"][0]["external"] = True
        self.write_json()
        self.assertEqual(validate_case(self.case), [])

    def test_check_cases_empty_root(self):
        root = Path(self._tmp.name) / "empty"
        root.mkdir()
        self.assertEqual(check_cases(root), [])

    def test_check_cases_collects_errors(self):
        root = Path(self._tmp.name) / "repo"
        (root / "cases").mkdir(parents=True)
        self.case.rename(root / "cases" / "demo")
        (root / "cases" / "broken").mkdir()
        errors = check_cases(root)
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("broken:"))


if __name__ == "__main__":
    unittest.main()
