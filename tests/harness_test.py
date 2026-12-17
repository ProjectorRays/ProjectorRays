import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from harness.sourcematch import (
    Result, cast_dump_dir, check_case, find_dump, normalize, script_prefix,
    unbuilt)
from harness.snapshot import (
    DecompileError,
    NoApprovedOutput,
    _run,
    compare_snapshot,
    format_diff,
    produce_snapshot,
    write_snapshot,
)
from harness.casefmt import canonical_file, check_cases, validate_case
from harness.inventory import Form, check_inventory, coverage, load_inventory
from harness.generate import (
    existing_members, hand_written_covers, is_generated, plan_cases,
    render_script, write_cases)
from harness.opcodes import load_unreachable, opcode_names, scan_lasm
from harness.discovery import TestInput, expected_dir_for, find_inputs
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

    def add_canonical(self, value, *names):
        self.member()["canonical"] = value
        for syntax in ("verbose", "dot"):
            for name in names:
                (self.case / "source" / syntax / "Internal" / name).write_text("x\n")
        self.write_json()

    def test_covers_must_be_strings(self):
        self.member()["covers"] = ["a/b/c"]
        self.write_json()
        self.assertEqual(validate_case(self.case), [])
        for bad in ("a/b/c", [1], [""], []):
            self.member()["covers"] = bad
            self.write_json()
            errors = validate_case(self.case)
            self.assertTrue(any("covers" in e for e in errors), bad)

    def test_canonical_string_ok(self):
        self.add_canonical("c.ls", "c.ls")
        self.assertEqual(validate_case(self.case), [])

    def test_canonical_by_version_ok(self):
        self.add_canonical({"d4": "a.ls", "d5": "b.ls"}, "a.ls", "b.ls")
        self.assertEqual(validate_case(self.case), [])

    def test_canonical_unknown_version_key(self):
        self.add_canonical({"d99": "a.ls"}, "a.ls")
        errors = validate_case(self.case)
        self.assertEqual(len(errors), 1)
        self.assertIn("canonical", errors[0])

    def test_canonical_key_outside_range(self):
        self.data["versions"]["min"] = "d5"
        self.add_canonical({"d4": "a.ls"}, "a.ls")
        errors = validate_case(self.case)
        self.assertEqual(len(errors), 1)
        self.assertIn("canonical", errors[0])

    def test_canonical_missing_file(self):
        self.add_canonical("c.ls")
        errors = validate_case(self.case)
        self.assertEqual(len(errors), 2)
        self.assertTrue(any("source/dot/Internal/c.ls" in e for e in errors))

    def test_canonical_bad_type(self):
        for value in (3, {}, "", {"d5": ""}, {"d5": 3}):
            self.add_canonical(value)
            errors = validate_case(self.case)
            self.assertTrue(errors, value)
            self.assertIn("canonical", errors[0])

    def test_canonical_file_selection(self):
        m = {"source": "s.ls", "canonical": {"d4": "a.ls", "d5": "b.ls"}}
        self.assertEqual(canonical_file(m, "d4"), "a.ls")
        self.assertEqual(canonical_file(m, "d4.0.4"), "a.ls")
        self.assertEqual(canonical_file(m, "d5"), "b.ls")
        self.assertEqual(canonical_file(m, "d12"), "b.ls")
        m = {"source": "s.ls", "canonical": {"d5": "b.ls"}}
        self.assertEqual(canonical_file(m, "d4"), "s.ls")
        self.assertEqual(canonical_file({"source": "s.ls"}, "d4"), "s.ls")
        self.assertEqual(canonical_file({"source": "s.ls", "canonical": "c.ls"}, "d4"), "c.ls")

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

    def test_cast_member_script_type(self):
        self.member()["type"] = "member"
        self.write_json()
        self.assertEqual(validate_case(self.case), [])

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

    def test_verbose_required_before_d7(self):
        self.data["syntaxes"] = ["dot"]
        (self.case / "files" / "d5-win-verbose").rmdir()
        self.write_json()
        errors = validate_case(self.case)
        self.assertEqual(len(errors), 1)
        self.assertIn("verbose", errors[0])
        self.data["versions"]["min"] = "d7"
        self.write_json()
        self.assertEqual(validate_case(self.case), [])

    def test_versions_min_after_max(self):
        self.data["versions"] = {"min": "d8", "max": "d5"}
        self.write_json()
        self.assertTrue(any("min" in e for e in validate_case(self.case)))

    def test_internal_cast_rules(self):
        self.data["casts"][0]["external"] = True
        self.write_json()
        self.assertTrue(any("internal" in e for e in validate_case(self.case)))

    def test_two_internal_casts(self):
        self.data["casts"].append(dict(self.data["casts"][0], name="Second"))
        for syntax in ("verbose", "dot"):
            src = self.case / "source" / syntax
            shutil.copytree(src / "Internal", src / "Second")
        self.write_json()
        self.assertEqual(validate_case(self.case), [])

    def test_null_movie_allows_no_internal_cast(self):
        self.data["movie"] = None
        self.data["casts"][0]["external"] = True
        self.write_json()
        self.assertEqual(validate_case(self.case), [])

    def test_null_movie_rejects_internal_cast(self):
        self.data["movie"] = None
        self.write_json()
        self.assertIn("demo: a case without a movie cannot have an internal cast",
                      validate_case(self.case))

    def test_source_must_be_utf8(self):
        (self.case / "source" / "dot" / "Internal" / "init.ls").write_bytes(b"-- \xa5\n")
        self.write_json()
        self.assertEqual(validate_case(self.case),
                         ["demo: source file source/dot/Internal/init.ls is not UTF-8"])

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


class CliTests(unittest.TestCase):
    RUN_TESTS = Path(__file__).parent / "run_tests.py"
    STUB_PATH = Path(__file__).parent / "stub_projectorrays.py"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "corpus"
        self.group = self.root / "cases" / "demo" / "files" / "d5-win-verbose"
        self.group.mkdir(parents=True)
        self.demo = self.write_input("demo.dxr", {
            "version": "5", "scripts": {"Internal/1.ls": "on x\nend\n"}})
        self.demo2 = self.write_input("DEMO2.DXR", {
            "version": "5", "scripts": {"Internal/2.ls": "on y\nend\n"}})

    def write_input(self, name, spec):
        path = self.group / name
        path.write_text(json.dumps(spec), encoding="utf-8")
        return path

    def run_cli(self, *args, root=True):
        cmd = [sys.executable, str(self.RUN_TESTS),
               "--projectorrays", str(self.STUB_PATH),
               "--wrapper", shlex.quote(sys.executable)]
        if root:
            cmd += ["--root", str(self.root)]
        return subprocess.run(cmd + list(args), capture_output=True, text=True)

    def test_input_rejects_filter_and_root(self):
        for extra in (["--filter", "x"], ["--root", str(self.root)]):
            result = self.run_cli("--input", str(self.demo), *extra, root=False)
            self.assertEqual(result.returncode, 2)
            self.assertIn("cannot be used with --input", result.stderr)

    def test_find_inputs_case_insensitive(self):
        names = [t.name for t in find_inputs(self.root)]
        self.assertEqual(names, ["demo/d5-win-verbose/DEMO2.DXR",
                                 "demo/d5-win-verbose/demo.dxr"])

    def test_testinput_syntax(self):
        base = Path("c/cases/x/files")
        self.assertEqual(TestInput.from_path(base / "d7-win-verbose" / "m.dxr").syntax, "verbose")
        self.assertEqual(TestInput.from_path(base / "d8-mac-dot" / "m.dxr").syntax, "dot")
        self.assertIsNone(TestInput.from_path(base / "misc" / "m.dxr").syntax)

    def test_run_one_uses_variant_syntax(self):
        group = self.root / "cases" / "syn" / "files" / "d8-mac-dot"
        group.mkdir(parents=True)
        path = group / "m.dxr"
        path.write_text(json.dumps(SyntaxHelper.spec), encoding="utf-8")
        result = self.run_cli("--input", str(path), "--regenerate", root=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        out = self.root / "cases" / "syn" / "expected" / "d8-mac-dot" / "m.dxr"
        self.assertEqual((out / "casts/Internal/1.ls").read_text(), "dot\n")
        result = self.run_cli("--input", str(path), root=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_expected_dir_for(self):
        self.assertEqual(
            expected_dir_for(Path("x/cases/demo/files/d5-win-verbose/demo.dxr")),
            Path("x/cases/demo/expected/d5-win-verbose/demo.dxr"))

    def test_no_approved_output_fails(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn("no approved output yet", result.stdout)

    def test_regenerate_then_pass(self):
        result = self.run_cli("--regenerate")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        expected = self.root / "cases" / "demo" / "expected" / "d5-win-verbose"
        self.assertTrue((expected / "demo.dxr").is_dir())
        self.assertTrue((expected / "DEMO2.DXR").is_dir())
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count("ok   "), 2)

    def test_change_detected(self):
        self.run_cli("--regenerate")
        self.write_input("demo.dxr", {
            "version": "5", "scripts": {"Internal/1.ls": "on z\nend\n"}})
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn("changed casts/", result.stdout)

    def test_single_input(self):
        result = self.run_cli("--input", str(self.demo), "--regenerate", root=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count("wrote "), 1)
        self.assertIn("demo/d5-win-verbose/demo.dxr", result.stdout)

    def test_filter(self):
        result = self.run_cli("--filter", "DEMO2", "--regenerate")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count("wrote "), 1)
        self.assertIn("DEMO2.DXR", result.stdout)

    def test_decompile_failure_reported(self):
        self.write_input("demo.dxr", {"exit": 2, "stderr": "boom\n"})
        result = self.run_cli("--filter", "demo.dxr")
        self.assertEqual(result.returncode, 1)
        self.assertIn("projectorrays exited with 2", result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_relative_input(self):
        cmd = [sys.executable, str(self.RUN_TESTS), "--projectorrays",
               str(self.STUB_PATH), "--wrapper", shlex.quote(sys.executable),
               "--input", "d5-win-verbose/demo.dxr", "--regenerate"]
        result = subprocess.run(cmd, capture_output=True, text=True,
                                cwd=str(self.group.parent))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("wrote demo/d5-win-verbose/demo.dxr", result.stdout)

    def test_input_outside_layout(self):
        stray = Path(self._tmp.name) / "stray.dxr"
        stray.write_text("{}")
        result = self.run_cli("--input", str(stray), root=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("<case>/files/<group>/<file>", result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_empty_root_passes(self):
        empty = Path(self._tmp.name) / "empty"
        empty.mkdir()
        cmd = [sys.executable, str(self.RUN_TESTS), "--projectorrays",
               str(self.STUB_PATH), "--root", str(empty)]
        result = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn("no test inputs found", result.stdout)

    def test_check_cases_flag(self):
        (self.root / "cases" / "demo" / "case.json").write_text("{not json")
        result = self.run_cli("--check-cases")
        self.assertEqual(result.returncode, 1)
        self.assertIn("demo:", result.stdout)




class SourceMatchTests(unittest.TestCase):
    REPORT = Path(__file__).parent / "source_report.py"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "data"
        self.case = self.root / "cases" / "demo"
        self.members = [{"number": 1, "name": "init", "type": "movie",
                         "source": "init.ls"}]
        self.casts = [{"name": "Internal", "external": False,
                       "members": self.members}]
        self.movie = "movie.dir"
        self.syntaxes = ["verbose"]
        self.versions = {"min": "d4", "max": "d12"}

    def build(self, source=None, approved=None, variant="d5-win-verbose",
              input_name="movie.dir", cast="Internal", extra_sources=None,
              dump_name="MovieScript 1 - init.ls"):
        """Writes case.json, source files and one approved dump."""
        self.case.mkdir(parents=True, exist_ok=True)
        (self.case / "case.json").write_text(json.dumps({
            "description": "demo", "versions": self.versions,
            "syntaxes": self.syntaxes, "movie": self.movie, "casts": self.casts}))
        syntax = variant.rsplit("-", 1)[1]
        for cast_def in self.casts:
            for syn in self.syntaxes:
                d = self.case / "source" / syn / cast_def["name"]
                d.mkdir(parents=True, exist_ok=True)
                for m in cast_def["members"]:
                    files = [m["source"]]
                    c = m.get("canonical")
                    if isinstance(c, str):
                        files.append(c)
                    elif isinstance(c, dict):
                        files.extend(c.values())
                    for f in files:
                        text = (extra_sources or {}).get(f)
                        if text is None:
                            text = source if source is not None else "on x\nend\n"
                        (d / f).write_bytes(text if isinstance(text, bytes)
                                            else text.encode("utf-8"))
        (self.case / "files" / variant).mkdir(parents=True, exist_ok=True)
        (self.case / "files" / variant / input_name).write_bytes(b"")
        if approved is not None:
            d = self.case / "expected" / variant / input_name / "casts" / cast
            d.mkdir(parents=True, exist_ok=True)
            (d / dump_name).write_bytes(
                approved if isinstance(approved, bytes) else approved.encode())
        return self.case

    def built(self):
        """check_case without the unbuilt variants the demo case declares."""
        return [r for r in check_case(self.case) if r.status != "unbuilt"]

    def statuses(self):
        return [r.status for r in self.built()]

    def test_match(self):
        self.build(approved="on x\nend\n")
        results = self.built()
        self.assertEqual(results, [Result("demo", "d5-win-verbose", "movie.dir",
                                          "Internal", 1, "match")])

    def test_differs_has_diff(self):
        self.build(approved="on y\nend\n")
        (result,) = self.built()
        self.assertEqual(result.status, "differs")
        self.assertIn("-on x", result.diff)
        self.assertIn("+on y", result.diff)

    def test_canonical_used_per_version(self):
        self.members[0]["canonical"] = {"d4": "a.ls", "d5": "b.ls"}
        self.build(approved="B\n", variant="d5-win-verbose",
                   extra_sources={"a.ls": "A\n", "b.ls": "B\n"})
        self.assertEqual(self.statuses(), ["match"])
        self.build(approved="A\n", variant="d4-mac-verbose",
                   extra_sources={"a.ls": "A\n", "b.ls": "B\n"})
        got = {r.variant: r.status for r in self.built()}
        self.assertEqual(got, {"d5-win-verbose": "match",
                               "d4-mac-verbose": "match"})

    def test_crlf_and_trailing_space_ignored(self):
        self.build(source="on x  \nend\n\n\n", approved="on x\r\nend \r\n")
        self.assertEqual(self.statuses(), ["match"])

    def test_leading_space_not_ignored(self):
        self.build(source="on x\n  put 1\nend\n",
                   approved="on x\n    put 1\nend\n")
        self.assertEqual(self.statuses(), ["differs"])

    def test_mac_roman_decoded(self):
        self.build(source='"café"', approved=b'"caf\x8e"',
                   variant="d5-mac-verbose")
        self.assertEqual(self.statuses(), ["match"])

    def test_windows_before_d11_is_mac_roman(self):
        self.build(source='"café"', approved=b'"caf\x8e"',
                   variant="d5-win-verbose")
        self.assertEqual(self.statuses(), ["match"])

    def test_d11_is_utf8(self):
        for variant in ("d11-win-verbose", "d11-mac-verbose"):
            self.build(source='"café"', approved='"café"'.encode(),
                       variant=variant)
        self.assertEqual(self.statuses(), ["match", "match"])

    def test_cp1252_byte_not_assumed(self):
        self.build(source='"café"', approved=b'"caf\xe9"',
                   variant="d5-win-verbose")
        self.assertEqual(self.statuses(), ["differs"])

    def test_missing_dump(self):
        self.build()
        (self.case / "expected" / "d5-win-verbose" / "movie.dir").mkdir(parents=True)
        (self.case / "expected" / "d5-win-verbose" / "movie.dir" / "casts"
         / "Internal").mkdir(parents=True)
        self.assertEqual(self.statuses(), ["missing"])

    def test_find_dump_names(self):
        d = Path(self._tmp.name) / "cast"
        d.mkdir()
        for name in ("MovieScript 3.ls", "ParentScript 3 - Foo.ls",
                     "MovieScript 30.ls", "MovieScript 3.lasm"):
            (d / name).write_text("")
        self.assertIsNone(find_dump(d, 4))
        self.assertIn(find_dump(d, 3).name,
                      ("MovieScript 3.ls", "ParentScript 3 - Foo.ls"))
        (d / "MovieScript 3.ls").unlink()
        self.assertEqual(find_dump(d, 3).name, "ParentScript 3 - Foo.ls")
        (d / "ParentScript 3 - Foo.ls").unlink()
        self.assertIsNone(find_dump(d, 3))

    def test_cast_dump_dir(self):
        inp = Path(self._tmp.name) / "in"
        (inp / "casts" / "Only").mkdir(parents=True)
        # A single folder of another name is not taken for the cast.
        self.assertIsNone(cast_dump_dir(inp, "Other"))
        self.assertEqual(cast_dump_dir(inp, "Only"), inp / "casts" / "Only")

    def test_misplaced_cast_folder(self):
        self.build(approved="on x\nend\n", cast="Untitled")
        self.assertEqual(self.built(), [Result(
            "demo", "d5-win-verbose", "movie.dir", "Internal", 0, "misplaced",
            detail="Untitled")])
        out = self.run_cli().stdout.splitlines()
        self.assertIn("misplaced demo/d5-win-verbose/movie.dir Internal (found Untitled)",
                      out)
        self.assertIn(" 1 misplaced,", out[-1])

    def test_external_cast_file_under_its_own_name_is_misplaced(self):
        self.casts[0].update(name="Lib", external=True)
        self.movie = None
        self.build(approved="on x\nend\n", input_name="Lib.cst", cast="Lib")
        self.assertEqual(self.statuses(), ["misplaced"])

    def test_script_prefix(self):
        table = {("movie", "d4"): "MovieScript", ("movie", "d12"): "MovieScript",
                 ("behavior", "d4"): "ScoreScript", ("behavior", "d5"): "ScoreScript",
                 ("behavior", "d6"): "BehaviorScript",
                 ("behavior", "d12"): "BehaviorScript",
                 ("parent", "d4"): "ScoreScript", ("parent", "d4.0.4"): "ScoreScript",
                 ("parent", "d5"): "ParentScript", ("parent", "d12"): "ParentScript",
                 ("member", "d4"): "CastScript", ("member", "d12"): "CastScript"}
        for (member_type, version), prefix in table.items():
            self.assertEqual(script_prefix(member_type, version), prefix,
                             (member_type, version))

    def test_wrong_script_type(self):
        self.members[0]["type"] = "behavior"
        self.build(approved="on x\nend\n", variant="d6-win-verbose",
                   dump_name="MovieScript 1 - init.ls")
        (result,) = self.built()
        self.assertEqual((result.status, result.detail),
                         ("wrong-type", "MovieScript 1 - init.ls"))
        out = self.run_cli().stdout.splitlines()
        self.assertIn("wrong-type demo/d6-win-verbose/movie.dir Internal #1 "
                      "(found MovieScript 1 - init.ls)", out)
        self.assertIn(" 1 wrong-type,", out[-1])
        self.build(approved="on x\nend\n", variant="d6-win-verbose",
                   dump_name="BehaviorScript 1 - init.ls")
        (self.case / "expected" / "d6-win-verbose" / "movie.dir" / "casts" / "Internal"
         / "MovieScript 1 - init.ls").unlink()
        self.assertEqual(self.statuses(), ["match"])
        self.build(approved="on x\nend\n", variant="d5-win-verbose",
                   dump_name="ScoreScript 1 - init.ls")
        self.assertEqual(self.statuses(), ["match", "match"])

    def test_unbuilt_variants(self):
        self.versions = {"min": "d6.5", "max": "d7"}
        self.syntaxes = ["verbose", "dot"]
        self.build(approved="on x\nend\n", variant="d7-win-dot")
        # Built but not approved yet is unbuilt too.
        (self.case / "files" / "d7-mac-verbose").mkdir()
        want = ["d6.5-win-verbose", "d6.5-mac-verbose", "d7-win-verbose",
                "d7-mac-verbose", "d7-mac-dot"]
        self.assertEqual(unbuilt(self.case), [
            Result("demo", v, "", "", 0, "unbuilt") for v in want])
        self.assertEqual([(r.variant, r.status) for r in check_case(self.case)],
                         [(v, "unbuilt") for v in want] + [("d7-win-dot", "match")])
        out = self.run_cli().stdout.splitlines()
        self.assertEqual(out[:5], ["unbuilt demo/%s" % v for v in want])
        self.assertEqual(out[-1], "1 match, 0 differ, 0 missing, 0 unmatched, "
                         "0 no-source, 0 misplaced, 0 wrong-type, 5 unbuilt")

    def test_d4_win_never_unbuilt(self):
        self.versions = {"min": "d4", "max": "d4"}
        self.build(approved="on x\nend\n", variant="d4-mac-verbose")
        self.assertEqual(unbuilt(self.case), [])

    def test_unbuilt_external_cast(self):
        self.versions = {"min": "d5", "max": "d5"}
        self.casts.append({"name": "lib", "external": True, "members": [
            {"number": 1, "name": "init", "type": "movie", "source": "init.ls"}]})
        for variant in ("d5-win-verbose", "d5-mac-verbose"):
            self.build(approved="on x\nend\n", variant=variant)
        self.build(approved="on x\nend\n", variant="d5-mac-verbose",
                   input_name="LIB.CCT", cast="lib")
        self.assertEqual(unbuilt(self.case), [
            Result("demo", "d5-win-verbose", "", "lib", 0, "unbuilt")])
        self.assertIn("unbuilt demo/d5-win-verbose/lib", self.run_cli().stdout)
        # So is a movie with no approved output.
        shutil.rmtree(self.case / "expected" / "d5-mac-verbose" / "movie.dir")
        self.assertEqual(unbuilt(self.case), [
            Result("demo", "d5-win-verbose", "", "lib", 0, "unbuilt"),
            Result("demo", "d5-mac-verbose", "", "Internal", 0, "unbuilt")])

    def test_normalize(self):
        self.assertEqual(normalize("a \r\nb\rc\n\n\n"), "a\nb\nc\n")

    def test_external_cast_input(self):
        self.casts.append({"name": "lib", "external": True, "members": [
            {"number": 1, "name": "init", "type": "movie", "source": "init.ls"}]})
        # A cast file decompiled on its own does not know its name, which
        # only the movie's cast list holds, so its cast folder is External.
        self.build(approved="on x\nend\n", input_name="lib.cct", cast="External")
        (result,) = self.built()
        self.assertEqual((result.cast, result.input, result.status),
                         ("lib", "lib.cct", "match"))

    def two_internal_casts(self):
        self.versions = {"min": "d5", "max": "d5"}
        self.casts.append({"name": "Second", "external": False, "members": [
            {"number": 1, "name": "counter", "type": "parent",
             "source": "counter.ls"}]})

    def test_two_internal_casts_in_one_movie(self):
        self.two_internal_casts()
        self.build(approved="on x\nend\n")
        self.build(approved="on x\nend\n", cast="Second",
                   dump_name="ParentScript 1 - counter.ls")
        self.assertEqual(self.built(), [
            Result("demo", "d5-win-verbose", "movie.dir", "Internal", 1, "match"),
            Result("demo", "d5-win-verbose", "movie.dir", "Second", 1, "match")])

    def test_second_internal_cast_without_dumps_is_missing(self):
        # The movie's other internal cast is not a misplaced folder.
        self.two_internal_casts()
        self.build(approved="on x\nend\n")
        self.assertEqual(self.built(), [
            Result("demo", "d5-win-verbose", "movie.dir", "Internal", 1, "match"),
            Result("demo", "d5-win-verbose", "movie.dir", "Second", 1, "missing")])

    def test_two_internal_casts_unbuilt_by_movie(self):
        self.two_internal_casts()
        for variant in ("d5-win-verbose", "d5-mac-verbose"):
            self.build(approved="on x\nend\n", variant=variant)
        self.assertEqual(unbuilt(self.case), [])

    def test_d4_shared_cast_under_internal(self):
        # A D4 shared cast is a movie, SHARED.DIR, so it dumps as Internal.
        self.versions = {"min": "d4", "max": "d4"}
        self.casts.append({"name": "Shared", "external": True, "members": [
            {"number": 3, "name": "helpers", "type": "movie", "source": "helpers.ls"}]})
        self.build(approved="on x\nend\n", variant="d4-mac-verbose",
                   input_name="Shared.dir", cast="Internal",
                   dump_name="MovieScript 3 - helpers.ls")
        (result,) = [r for r in self.built() if r.cast == "Shared"]
        self.assertEqual((result.input, result.status), ("Shared.dir", "match"))

    def test_unrelated_input_unmatched(self):
        self.versions = {"min": "d5", "max": "d5"}
        self.build(approved="on x\nend\n", input_name="other.dxr")
        self.assertEqual(self.built(), [Result(
            "demo", "d5-win-verbose", "other.dxr", "", 0, "unmatched")])
        out = self.run_cli().stdout.splitlines()
        self.assertIn("unmatched demo/d5-win-verbose/other.dxr", out)
        self.assertEqual(out[-1], "0 match, 0 differ, 0 missing, 1 unmatched, "
                         "0 no-source, 0 misplaced, 0 wrong-type, 2 unbuilt")

    def test_missing_source_is_no_source(self):
        self.build(approved="on x\nend\n")
        (self.case / "source" / "verbose" / "Internal" / "init.ls").unlink()
        self.assertEqual(self.statuses(), ["no-source"])

    def test_undeclared_syntax_is_no_source(self):
        self.build(approved="on x\nend\n", variant="d8-win-dot")
        self.assertEqual(self.statuses(), ["no-source"])

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(self.REPORT), "--root",
                               str(self.root)] + list(args),
                              capture_output=True, text=True)

    def test_cli_summary_and_exit_code(self):
        self.versions = {"min": "d5", "max": "d5"}
        self.build(approved="on y\nend\n")
        result = self.run_cli()
        self.assertEqual(result.returncode, 0)
        lines = result.stdout.splitlines()
        self.assertEqual(lines, [
            "unbuilt demo/d5-mac-verbose",
            "differs demo/d5-win-verbose/movie.dir Internal #1",
            "0 match, 1 differ, 0 missing, 0 unmatched, 0 no-source, "
            "0 misplaced, 0 wrong-type, 1 unbuilt"])
        self.assertNotIn("+on y", result.stdout)
        self.assertIn("+on y", self.run_cli("--diff").stdout)
        self.assertEqual(self.run_cli("--filter", "nomatch").stdout.splitlines()[-1],
                         "0 match, 0 differ, 0 missing, 0 unmatched, 0 no-source, "
                         "0 misplaced, 0 wrong-type, 0 unbuilt")

    def test_cli_nothing_to_check_exits_2(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn("no cases", result.stdout)
        (self.root / "cases").mkdir(parents=True)
        result = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn("no cases", result.stdout)

    def test_cli_invalid_case_exits_2(self):
        self.build(approved="on x\nend\n")
        (self.case / "case.json").write_text("{bad")
        result = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn("case.json", result.stdout + result.stderr)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.form = {"id": "basic", "verbose": "set x to 1", "dot": "x = 1"}
        self.entry = {"name": "assignment", "kind": "construct",
                      "versions": {"min": "d4", "max": "d12"},
                      "forms": [self.form]}
        self.write()

    def write(self):
        write_json(self.root / "inventory" / "constructs.json",
                   {"area": "constructs", "entries": [self.entry]})

    def errors(self):
        self.write()
        return check_inventory(self.root)

    def test_valid_inventory(self):
        self.assertEqual(self.errors(), [])
        forms = load_inventory(self.root)
        self.assertEqual(len(forms), 1)
        self.assertEqual(forms[0].key, "constructs/assignment/basic")
        self.assertEqual((forms[0].min, forms[0].max), (0, version_index("d12")))
        self.assertEqual(forms[0].script_type, "movie")

    def test_dot_required_from_d7(self):
        del self.form["dot"]
        self.assertTrue(any("dot" in e for e in self.errors()))

    def test_dot_forbidden_before_d7(self):
        self.entry["versions"]["max"] = "d6.5"
        self.assertTrue(any("dot" in e for e in self.errors()))
        del self.form["dot"]
        self.assertEqual(self.errors(), [])

    def test_form_range_outside_entry(self):
        self.entry["versions"] = {"min": "d5", "max": "d12"}
        self.form["versions"] = {"min": "d4", "max": "d12"}
        self.assertTrue(any("outside" in e for e in self.errors()))

    def test_duplicate_form_id(self):
        self.entry["forms"].append(dict(self.form))
        self.assertTrue(any("duplicate" in e for e in self.errors()))

    def test_sources_not_allowed(self):
        # Citations stay out of the public corpus.
        self.entry["sources"] = ["a dictionary, p. 1"]
        self.assertTrue(any("sources" in e for e in self.errors()))

    def test_unknown_kind(self):
        self.entry["kind"] = "gadget"
        self.assertTrue(any("kind" in e for e in self.errors()))

    def test_unknown_field(self):
        self.form["extra"] = 1
        self.assertTrue(any("extra" in e for e in self.errors()))

    def test_area_must_match_file_name(self):
        write_json(self.root / "inventory" / "constructs.json",
                   {"area": "commands", "entries": [self.entry]})
        errors = check_inventory(self.root)
        self.assertEqual(len(errors), 1)
        self.assertIn("does not match the file name", errors[0])

    def test_canonical_dot_needs_dot(self):
        self.entry["versions"]["max"] = "d6.5"
        del self.form["dot"]
        self.form["canonical_dot"] = "x = 1"
        self.assertTrue(any("canonical_dot needs dot" in e for e in self.errors()))

    def test_form_id_without_slash(self):
        self.form["id"] = "a/b"
        errors = self.errors()
        self.assertEqual(len(errors), 1)
        self.assertIn("/", errors[0])
        self.assertEqual(load_inventory(self.root), [])

    def test_missing_inventory_folder(self):
        shutil.rmtree(self.root / "inventory")
        errors = check_inventory(self.root)
        self.assertEqual(len(errors), 1)
        self.assertIn("inventory", errors[0])

    def test_canonical_by_version_in_inventory(self):
        self.form["canonical_verbose"] = {"d4": "set x to 1", "d7": "set x to 2"}
        self.form["canonical_dot"] = "x = 1"
        self.assertEqual(self.errors(), [])
        self.form["canonical_verbose"] = {"d3": "a"}
        self.assertTrue(any("canonical_verbose" in e for e in self.errors()))
        self.form["canonical_verbose"] = {"d4": ""}
        self.assertTrue(any("canonical_verbose" in e for e in self.errors()))


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        write_json(self.root / "inventory" / "constructs.json", {
            "area": "constructs",
            "entries": [{"name": "assignment", "kind": "construct",
                         "versions": {"min": "d5", "max": "d12"}, 
                         "forms": [{"id": "basic", "verbose": "set x to 1",
                                    "dot": "x = 1"}]}]})
        self.key = "constructs/assignment/basic"

    def case(self, covers, vmin="d4", vmax="d12", syntaxes=("verbose", "dot"),
             member_type="movie"):
        write_json(self.root / "cases" / "c1" / "case.json", {
            "description": "d", "versions": {"min": vmin, "max": vmax},
            "syntaxes": list(syntaxes), "movie": "m.dir",
            "casts": [{"name": "Internal", "external": False, "members": [
                {"number": 1, "name": "m", "type": member_type, "source": "m.ls",
                 "covers": covers}]}]})

    def build_all(self, vmin="d4", vmax="d12", syntaxes=("verbose", "dot")):
        """Gives c1 sources, and files/ and expected/ for every variant."""
        for syntax in syntaxes:
            path = self.root / "cases" / "c1" / "source" / syntax / "Internal" / "m.ls"
            path.parent.mkdir(parents=True)
            path.write_text("on m\nend\n")
        for variant in case_variants(vmin, vmax, syntaxes):
            files = self.root / "cases" / "c1" / "files" / variant
            files.mkdir(parents=True)
            (files / "m.dir").write_bytes(b"")
            (self.root / "cases" / "c1" / "expected" / variant / "m.dir").mkdir(parents=True)

    def run_cli(self, *args):
        cli = str(Path(__file__).resolve().parent / "coverage.py")
        return subprocess.run([sys.executable, cli, "--root", str(self.root)]
                              + list(args), capture_output=True, text=True)

    def test_coverage_gap_reported(self):
        lines = coverage(self.root)
        self.assertEqual(len(lines), 1)
        self.assertIn(self.key, lines[0])
        self.assertTrue(lines[0].startswith("uncovered"))

    def test_covered_by_wider_case(self):
        self.case([self.key])
        self.assertEqual(coverage(self.root), [])

    def test_not_covered_by_narrower_case(self):
        self.case([self.key], vmin="d6")
        lines = coverage(self.root)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("uncovered"))

    def test_not_covered_without_dot_syntax(self):
        self.case([self.key], syntaxes=("verbose",))
        lines = coverage(self.root)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("uncovered"))

    def test_not_covered_without_verbose_syntax(self):
        self.case([self.key], syntaxes=("dot",))
        lines = coverage(self.root)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("uncovered"))

    def test_not_covered_by_other_script_type(self):
        self.case([self.key], member_type="parent")
        lines = coverage(self.root)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("uncovered"))

    def test_unknown_covers_key(self):
        self.case([self.key, "constructs/assignment/nope"])
        lines = coverage(self.root)
        self.assertEqual(len(lines), 1)
        self.assertIn("constructs/assignment/nope", lines[0])
        self.assertFalse(lines[0].startswith("uncovered"))

    def test_cli(self):
        self.case([self.key])
        self.build_all()
        r = self.run_cli()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(r.stdout.splitlines(), ["1 forms, 1 covered, 0 unbuilt"])
        self.case([])  # invalid: covers must not be empty
        r = self.run_cli()
        self.assertEqual(r.returncode, 1)
        self.assertIn("c1: casts[0].members[0]: covers must be", r.stdout)
        self.case(["constructs/assignment/other"])
        r = self.run_cli()
        self.assertEqual(r.returncode, 1)
        self.assertIn("uncovered " + self.key, r.stdout)
        r = self.run_cli("--check-format")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_cli_unbuilt_fails(self):
        self.case([self.key])
        self.build_all()
        shutil.rmtree(self.root / "cases" / "c1" / "expected" / "d8-mac-dot")
        r = self.run_cli()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(r.stdout.splitlines(), [
            "unbuilt c1/d8-mac-dot", "1 forms, 1 covered, 1 unbuilt"])

    def test_cli_nothing_to_check_exits_2(self):
        shutil.rmtree(self.root / "inventory")
        for args in ((), ("--check-format",)):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 2, r.stdout)
            self.assertIn("no inventory", r.stdout)
        (self.root / "inventory").mkdir()
        for args in ((), ("--check-format",)):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 2, r.stdout)
            self.assertIn("no inventory", r.stdout)
        write_json(self.root / "inventory" / "constructs.json",
                   {"area": "constructs", "entries": []})
        r = self.run_cli()
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("no forms", r.stdout)


def gen_form(entry, fid="basic", area="constants", vmin="d4", vmax="d12",
             verbose=None, dot=None, kind="constant", script_type="movie",
             canonical_verbose=None, canonical_dot=None):
    verbose = verbose or "put %s into x" % entry
    if dot is None and version_index(vmax) >= version_index("d7"):
        dot = verbose
    return Form(area, entry, fid, kind, version_index(vmin), version_index(vmax),
                verbose, dot, canonical_verbose, canonical_dot, script_type)


class GenerateTests(unittest.TestCase):
    CLI = Path(__file__).resolve().parent / "generate_cases.py"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.cases = self.root / "cases"
        self.entries = [
            {"name": "EMPTY", "kind": "constant",
             "versions": {"min": "d4", "max": "d12"}, 
             "forms": [{"id": "put", "verbose": "put EMPTY into x",
                        "dot": "put EMPTY into x",
                        "canonical_verbose": "set x to EMPTY",
                        "canonical_dot": "x = EMPTY"}]},
            {"name": "PI", "kind": "constant",
             "versions": {"min": "d5", "max": "d6.5"}, 
             "forms": [{"id": "put", "verbose": "put PI into x"}]},
        ]
        self.write_inventory()

    def write_inventory(self):
        write_json(self.root / "inventory" / "constants.json",
                   {"area": "constants", "entries": self.entries})
        self.assertEqual(check_inventory(self.root), [])

    def generate(self, max_members=40):
        forms = load_inventory(self.root)
        specs = plan_cases(forms, max_members, hand_written_covers(self.root, forms),
                           existing_members(self.cases))
        return write_cases(specs, self.cases)

    def members(self, name):
        return [(m["number"], m["name"])
                for m in self.case_json(name)["casts"][0]["members"]]

    def add_entry(self, name, vmin="d4", vmax="d12"):
        form = {"id": "put", "verbose": "put %s into x" % name}
        if version_index(vmax) >= version_index("d7"):
            form["dot"] = form["verbose"]
        self.entries.append({"name": name, "kind": "constant",
                             "versions": {"min": vmin, "max": vmax},
                             "forms": [form]})
        self.write_inventory()

    def tree(self):
        return {str(p.relative_to(self.root)): p.read_bytes()
                for p in sorted(self.root.rglob("*")) if p.is_file()}

    def case_json(self, name):
        return json.loads((self.cases / name / "case.json").read_text())

    def test_generated_case_names(self):
        for name in ("constants-d4-d12", "constants-d4_0_4-d11_5-2",
                     "commands-d5-d6_5-10"):
            self.assertTrue(is_generated(name), name)
        for name in ("pilot", "multicast", "d4shared", "twointernal",
                     "constants-d4-d99", "constants-d4-d12-1", "constants-d4-d12-x",
                     "-d4-d12"):
            self.assertFalse(is_generated(name), name)

    def test_groups_by_area_and_range(self):
        forms = [gen_form("TAB"), gen_form("EMPTY", "b"), gen_form("EMPTY", "a"),
                 gen_form("PI", vmin="d5"), gen_form("beep", area="commands"),
                 gen_form("QUOTE", vmin="d4.0.4", vmax="d11.5")]
        specs = plan_cases(forms)
        self.assertEqual([s.name for s in specs], [
            "commands-d4-d12", "constants-d4-d12",
            "constants-d4_0_4-d11_5", "constants-d5-d12"])
        spec = specs[1]
        self.assertEqual(spec.versions, ("d4", "d12"))
        self.assertEqual([(m.number, m.name, m.type) for m in spec.members],
                         [(1, "EMPTY", "movie"), (2, "TAB", "movie")])
        self.assertEqual([f.id for f in spec.members[0].forms], ["a", "b"])

    def test_member_per_script_type(self):
        forms = [gen_form("EMPTY"), gen_form("EMPTY", "p", script_type="parent")]
        (spec,) = plan_cases(forms)
        self.assertEqual([(m.number, m.type) for m in spec.members],
                         [(1, "movie"), (2, "parent")])

    def test_split_over_max_members(self):
        forms = [gen_form(name) for name in ("E", "D", "C", "B", "A")]
        specs = plan_cases(forms, max_members=2)
        self.assertEqual([s.name for s in specs], [
            "constants-d4-d12", "constants-d4-d12-2", "constants-d4-d12-3"])
        self.assertEqual([[(m.number, m.name) for m in s.members] for s in specs],
                         [[(1, "A"), (2, "B")], [(1, "C"), (2, "D")], [(1, "E")]])

    def test_inserted_entry_keeps_existing_numbers(self):
        self.add_entry("TAB")
        self.generate()
        case = self.cases / "constants-d4-d12"
        before = {p: p.read_bytes() for p in (case / "source").rglob("*")
                  if p.is_file()}
        self.assertEqual(self.members(case.name), [(1, "EMPTY"), (2, "TAB")])
        self.add_entry("BACKSPACE")  # sorts first
        self.assertEqual(self.generate(), [case.name])
        self.assertEqual(self.members(case.name),
                         [(1, "EMPTY"), (2, "TAB"), (3, "BACKSPACE")])
        for path, data in before.items():
            self.assertEqual(path.read_bytes(), data, path)
        self.assertEqual(
            (case / "source" / "verbose" / "Internal" / "m3.ls").read_text(),
            "on test3\n  put BACKSPACE into x\nend\n")
        self.assertEqual(self.generate(), [])

    def test_inserted_entry_does_not_cross_split(self):
        self.entries[:] = []
        for name in ("E", "D", "C", "B", "A"):
            self.add_entry(name)
        self.generate(max_members=2)
        names = ["constants-d4-d12", "constants-d4-d12-2",
                 "constants-d4-d12-3"]
        self.assertEqual([self.members(n) for n in names],
                         [[(1, "A"), (2, "B")], [(1, "C"), (2, "D")], [(1, "E")]])
        self.add_entry("0")
        self.assertEqual(self.generate(max_members=2), ["constants-d4-d12-3"])
        self.assertEqual([self.members(n) for n in names],
                         [[(1, "A"), (2, "B")], [(1, "C"), (2, "D")],
                          [(1, "E"), (2, "0")]])
        # A full set of cases continues in a new one.
        self.add_entry("00")
        self.assertEqual(self.generate(max_members=2), ["constants-d4-d12-4"])
        self.assertEqual(self.members("constants-d4-d12-4"), [(1, "00")])

    def test_removed_entry_leaves_others_numbered(self):
        self.add_entry("TAB")
        self.add_entry("ZERO")
        self.generate()
        del self.entries[0]  # EMPTY, member 1
        self.write_inventory()
        self.assertEqual(self.generate(), ["constants-d4-d12"])
        self.assertEqual(self.members("constants-d4-d12"), [(2, "TAB"), (3, "ZERO")])
        self.add_entry("QUOTE")
        self.generate()
        self.assertEqual(self.members("constants-d4-d12"),
                         [(2, "TAB"), (3, "ZERO"), (4, "QUOTE")])

    def test_entry_moving_range_leaves_its_case(self):
        self.add_entry("TAB")
        self.generate()
        self.entries[1]["versions"] = {"min": "d4", "max": "d12"}  # PI
        self.entries[1]["forms"][0]["dot"] = "put PI into x"
        self.write_inventory()
        self.assertEqual(self.generate(), ["constants-d4-d12",
                                           "constants-d5-d6_5"])
        self.assertEqual(self.members("constants-d4-d12"),
                         [(1, "EMPTY"), (2, "TAB"), (3, "PI")])

    def test_unsafe_entry_name_gets_safe_member_name(self):
        forms = [gen_form("/", verbose="set x to 4 / 2", kind="operator"),
                 gen_form("*", verbose="set x to 4 * 2", kind="operator")]
        (spec,) = plan_cases(forms)
        self.assertEqual([m.name for m in spec.members], ["entry1", "entry2"])
        write_cases([spec], self.cases)
        self.assertEqual(validate_case(self.cases / spec.name), [])
        members = self.case_json(spec.name)["casts"][0]["members"]
        self.assertEqual([m["covers"] for m in members],
                         [["constants/*/basic"], ["constants///basic"]])

    def test_long_entry_name_gets_safe_member_name(self):
        forms = [gen_form("a" * 31), gen_form("b" * 32)]
        (spec,) = plan_cases(forms)
        self.assertEqual([m.name for m in spec.members], ["a" * 31, "entry2"])
        self.assertEqual(spec.members[1].forms[0].key, "constants/%s/basic" % ("b" * 32))

    def test_skips_forms_covered_by_hand_written_case(self):
        write_json(self.cases / "pilot" / "case.json", {
            "description": "d", "versions": {"min": "d4", "max": "d12"},
            "syntaxes": ["verbose", "dot"],
            "casts": [{"name": "Internal", "external": False, "members": [
                {"number": 1, "name": "m", "type": "movie", "source": "m.ls",
                 "covers": ["constants/EMPTY/put"]}]}]})
        self.generate()
        self.assertEqual(sorted(p.name for p in self.cases.iterdir()),
                         ["constants-d5-d6_5", "pilot"])
        # Generated cases' own covers do not count as hand-written.
        write_json(self.cases / "pilot" / "case.json", {})
        self.generate()
        self.assertEqual(hand_written_covers(self.root, load_inventory(self.root)), set())
        self.assertTrue((self.cases / "constants-d4-d12" / "case.json").is_file())

    def test_hand_written_case_must_cover_like_coverage(self):
        # A case that does not span the form's range or has another member
        # type does not cover it, so the form still gets a generated case.
        for versions, member_type in ((("d7", "d12"), "movie"), (("d4", "d12"), "parent")):
            write_json(self.cases / "pilot" / "case.json", {
                "description": "d", "versions": {"min": versions[0], "max": versions[1]},
                "syntaxes": ["verbose", "dot"],
                "casts": [{"name": "Internal", "external": False, "members": [
                    {"number": 1, "name": "m", "type": member_type, "source": "m.ls",
                     "covers": ["constants/EMPTY/put"]}]}]})
            self.assertEqual(hand_written_covers(self.root, load_inventory(self.root)), set())
            self.generate()
            self.assertEqual(self.members("constants-d4-d12"), [(1, "EMPTY")])

    def test_dot_sources_only_from_d7(self):
        self.generate()
        late, early = self.cases / "constants-d4-d12", self.cases / "constants-d5-d6_5"
        self.assertEqual(self.case_json(late.name)["syntaxes"], ["verbose", "dot"])
        self.assertEqual(self.case_json(early.name)["syntaxes"], ["verbose"])
        self.assertTrue((late / "source" / "dot" / "Internal" / "m1.ls").is_file())
        self.assertTrue((early / "source" / "verbose" / "Internal" / "m1.ls").is_file())
        self.assertFalse((early / "source" / "dot").exists())

    def test_render_movie_script(self):
        forms = [gen_form("EMPTY", "b", verbose="put RETURN into y"),
                 gen_form("EMPTY", "a", verbose="if x then\n  beep\nend if")]
        self.assertEqual(render_script(forms, "verbose", "movie", number=3),
                         "on test3\n  if x then\n    beep\n  end if\n"
                         "  put RETURN into y\nend\n")

    def test_render_parent_and_behavior(self):
        forms = [gen_form("EMPTY", verbose="set x to 1", dot="x = 1")]
        self.assertEqual(render_script(forms, "dot", "parent"),
                         "on new me\n  x = 1\n  return me\nend\n")
        for script_type in ("behavior", "member"):
            self.assertEqual(render_script(forms, "verbose", script_type),
                             "on mouseUp me\n  set x to 1\nend\n")
        events = [gen_form("startMovie", verbose="on startMovie\n  beep\nend",
                           kind="event")]
        self.assertEqual(render_script(events, "verbose", "movie"),
                         "on startMovie\n  beep\nend\n")

    def test_canonical_files_written_and_referenced(self):
        self.entries[0]["forms"].append(
            {"id": "set", "verbose": "set x to RETURN", "dot": "x = RETURN",
             "canonical_verbose": {"d5": "set x to RETURN -- d5"}})
        self.write_inventory()
        self.generate()
        case = self.cases / "constants-d4-d12"
        self.assertEqual(validate_case(case), [])
        (member,) = self.case_json(case.name)["casts"][0]["members"]
        self.assertEqual(member["canonical"], {"d4": "m1.d4.ls", "d5": "m1.d5.ls"})
        src = case / "source"
        self.assertEqual((src / "verbose" / "Internal" / "m1.ls").read_text(),
                         "on test1\n  put EMPTY into x\n  set x to RETURN\nend\n")
        self.assertEqual((src / "verbose" / "Internal" / "m1.d4.ls").read_text(),
                         "on test1\n  set x to EMPTY\n  set x to RETURN\nend\n")
        self.assertEqual((src / "verbose" / "Internal" / "m1.d5.ls").read_text(),
                         "on test1\n  set x to EMPTY\n  set x to RETURN -- d5\nend\n")
        self.assertEqual((src / "dot" / "Internal" / "m1.d5.ls").read_text(),
                         "on test1\n  x = EMPTY\n  x = RETURN\nend\n")
        # Without per-version keys there is one canonical file.
        del self.entries[0]["forms"][1]
        self.write_inventory()
        self.generate()
        (member,) = self.case_json(case.name)["casts"][0]["members"]
        self.assertEqual(member["canonical"], "m1.canonical.ls")
        self.assertEqual(sorted(p.name for p in (src / "dot" / "Internal").iterdir()),
                         ["m1.canonical.ls", "m1.ls"])
        self.assertEqual((src / "dot" / "Internal" / "m1.canonical.ls").read_text(),
                         "on test1\n  x = EMPTY\nend\n")
        # Without any canonical text there is none.
        early = self.case_json("constants-d5-d6_5")["casts"][0]["members"][0]
        self.assertNotIn("canonical", early)

    def test_generated_case_validates(self):
        self.generate()
        for case in sorted(self.cases.iterdir()):
            self.assertEqual(validate_case(case), [])
        data = self.case_json("constants-d4-d12")
        self.assertEqual(data["movie"], "GEN.dir")
        self.assertEqual(data["versions"], {"min": "d4", "max": "d12"})
        (cast,) = data["casts"]
        self.assertEqual((cast["name"], cast["external"]), ("Internal", False))
        self.assertEqual(cast["members"][0]["covers"], ["constants/EMPTY/put"])
        self.assertEqual(cast["members"][0]["name"], "EMPTY")
        self.assertEqual(cast["members"][0]["source"], "m1.ls")

    def test_deterministic(self):
        self.assertEqual(self.generate(),
                         ["constants-d4-d12", "constants-d5-d6_5"])
        first = self.tree()
        self.assertEqual(self.generate(), [])
        self.assertEqual(self.tree(), first)
        for path in self.root.rglob("*.ls"):
            self.assertNotIn(b"\r", path.read_bytes())

    def test_never_touches_files_expected_or_hand_cases(self):
        self.generate()
        gen = self.cases / "constants-d4-d12"
        kept = {gen / "files" / "d7-win-dot" / "GEN.dxr": b"movie",
                gen / "expected" / "d7-win-dot" / "GEN.dxr" / "version.txt": b"7",
                self.cases / "hand" / "case.json": b"{bad",
                self.cases / "hand" / "source" / "x.ls": b"x",
                self.cases / "constants-d5-d6_5" / "files" / "a.dir": b"m"}
        for path, data in kept.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        # Edit a generated source by hand: the generator rewrites it.
        (gen / "source" / "verbose" / "Internal" / "m1.ls").write_text("junk\n")
        (gen / "source" / "verbose" / "Internal" / "stray.ls").write_text("junk\n")
        self.assertEqual(self.generate(), ["constants-d4-d12"])
        self.assertFalse((gen / "source" / "verbose" / "Internal" / "stray.ls").exists())
        # Drop PI: its case loses case.json and source/, keeps files/.
        del self.entries[1]
        self.write_inventory()
        self.assertEqual(self.generate(), ["constants-d5-d6_5"])
        stale = self.cases / "constants-d5-d6_5"
        self.assertFalse((stale / "case.json").exists())
        self.assertFalse((stale / "source").exists())
        for path, data in kept.items():
            self.assertEqual(path.read_bytes(), data)
        # A stale case with nothing else in it is removed entirely.
        (stale / "files" / "a.dir").unlink()
        (stale / "files").rmdir()
        self.entries.append({"name": "TAB", "kind": "constant",
                             "versions": {"min": "d5", "max": "d6"}, 
                             "forms": [{"id": "put", "verbose": "put TAB into x"}]})
        self.write_inventory()
        self.generate()
        del self.entries[-1]
        self.write_inventory()
        self.assertEqual(self.generate(), ["constants-d5-d6"])
        self.assertFalse((self.cases / "constants-d5-d6").exists())

    def test_reports_changed_after_inventory_edit(self):
        self.generate()
        self.entries[1]["forms"][0]["verbose"] = "put PI into y"
        self.write_inventory()
        self.assertEqual(self.generate(), ["constants-d5-d6_5"])

    def test_generated_cases_cover_their_forms(self):
        self.assertTrue(coverage(self.root))
        self.generate()
        self.assertEqual(coverage(self.root), [])

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(self.CLI), "--root",
                               str(self.root)] + list(args),
                              capture_output=True, text=True)

    def test_cli(self):
        r = self.run_cli()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines(), [
            "changed constants-d4-d12: rebuild its movies",
            "changed constants-d5-d6_5: rebuild its movies",
            "2 cases, 2 changed"])
        self.assertEqual(self.run_cli().stdout.splitlines(), ["2 cases, 0 changed"])
        (self.cases / "constants-d5-d6_5" / "files").mkdir()
        del self.entries[1]
        self.write_inventory()
        out = self.run_cli("--max-members", "1").stdout.splitlines()
        self.assertEqual(out[0], "removed constants-d5-d6_5")
        self.assertIn("stale constants-d5-d6_5", out[1])
        self.assertEqual(out[-1], "1 cases, 1 changed")

    def test_generate_cases_default_max_members(self):
        self.entries = []
        for i in range(151):
            self.add_entry("C%03d" % i)
        r = self.run_cli()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(self.members("constants-d4-d12")), 150)
        self.assertEqual(len(self.members("constants-d4-d12-2")), 1)
        self.assertEqual(r.stdout.splitlines()[-1], "2 cases, 2 changed")

    def test_cli_keeps_member_numbers(self):
        self.add_entry("TAB")
        self.run_cli()
        self.add_entry("BACKSPACE")
        self.assertEqual(self.run_cli().stdout.splitlines(), [
            "changed constants-d4-d12: rebuild its movies",
            "2 cases, 1 changed"])
        self.assertEqual(self.members("constants-d4-d12"),
                         [(1, "EMPTY"), (2, "TAB"), (3, "BACKSPACE")])

    def test_cli_refuses_invalid_inventory(self):
        self.entries[0]["kind"] = "gadget"
        write_json(self.root / "inventory" / "constants.json",
                   {"area": "constants", "entries": self.entries})
        r = self.run_cli()
        self.assertEqual(r.returncode, 1)
        self.assertIn("kind", r.stdout)
        self.assertFalse(self.cases.exists())


REPO = Path(__file__).resolve().parent.parent
LASM_DIR = Path("cases/c1/expected/d5-win-verbose/M.dir/casts/Internal")


class OpcodeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "cases").mkdir()

    def names_file(self, names):
        path = self.root / "names.cpp"
        body = "".join('\t{ kOp%s,\t\t"%s" },\n' % (n.capitalize(), n) for n in names)
        path.write_text("std::map<unsigned int, std::string> StandardNames::opcodeNames = {\n"
                        "\t// single-byte\n" + body + "};\n\n"
                        "std::map<unsigned int, std::string> StandardNames::binaryOpNames = {\n"
                        '\t{ kOpMul, "*" }\n};\n')
        return path

    def lasm(self, name, data):
        path = self.root / LASM_DIR / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def run_cli(self, names):
        cli = str(Path(__file__).resolve().parent / "opcode_coverage.py")
        return subprocess.run([sys.executable, cli, "--root", str(self.root),
                               "--names", str(self.names_file(names))],
                              capture_output=True, text=True)

    def test_names_parsed_in_order(self):
        self.assertEqual(opcode_names(self.names_file(["ret", "pushint8"])),
                         ["ret", "pushint8"])

    def test_names_missing_map(self):
        path = self.root / "names.cpp"
        path.write_text('std::map<unsigned int, std::string> binaryOpNames = {\n'
                        '\t{ kOpMul, "*" }\n};\n')
        with self.assertRaises(ValueError):
            opcode_names(path)

    def test_real_names_match_enum(self):
        names = opcode_names(REPO / "src" / "lingodec" / "names.cpp")
        enum = (REPO / "src" / "lingodec" / "enums.h").read_text()
        count = len(re.findall(r"^\s*kOp\w+\s*=", enum, re.MULTILINE))
        self.assertEqual(len(names), count)
        self.assertIn("ret", names)
        self.assertIn("newobj", names)

    def test_scan_finds_opcodes(self):
        text = b"on x\n  [  0] pushint8 1 ...... <1>\n  [  2] ret\n"
        path = self.lasm("MovieScript 1.lasm", text)
        (path.parent / "MovieScript 1.ls").write_bytes(b"  [  0] pushzero\n")
        found = scan_lasm(self.root)
        self.assertEqual(set(found), {"pushint8", "ret"})
        self.assertEqual(found["ret"], [path])

    def test_scan_non_utf8_bytes(self):
        self.lasm("m.lasm", b"on x\n  [  0] pushcons 0 ...... <\"\x8e\xff\">\n")
        self.assertEqual(set(scan_lasm(self.root)), {"pushcons"})

    def test_cli_reports_unseen_and_unknown(self):
        self.lasm("m.lasm", b"on x\n  [  0] pushint8 1\n  [  2] unk2B 3\n  [  4] ret\n")
        result = self.run_cli(["ret", "pushint8", "pushzero"])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], "unseen pushzero")
        self.assertTrue(lines[1].startswith("unknown unk2B in cases/c1/"), lines[1])
        self.assertEqual(lines[2], "3 opcodes, 2 seen, 0 unreachable")
        self.assertEqual(len(lines), 3)

    def test_cli_all_seen(self):
        self.lasm("m.lasm", b"on x\n  [  0] pushint8 1\n  [  2] ret\n")
        result = self.run_cli(["ret", "pushint8"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1],
                         "2 opcodes, 2 seen, 0 unreachable")

    def unreachable(self, data):
        (self.root / "opcodes.json").write_text(json.dumps(data))

    def test_load_unreachable_absent(self):
        self.assertEqual(load_unreachable(self.root), {})

    def test_load_unreachable(self):
        self.unreachable({"unreachable": {"swap": "no Lingo form"}})
        self.assertEqual(load_unreachable(self.root), {"swap": "no Lingo form"})

    def test_load_unreachable_bad_shape(self):
        for data in ([], {}, {"unreachable": []}, {"unreachable": {"swap": 1}},
                     {"unreachable": {"swap": ""}}):
            self.unreachable(data)
            with self.assertRaises(ValueError, msg=str(data)):
                load_unreachable(self.root)
        (self.root / "opcodes.json").write_text("{")
        with self.assertRaises(ValueError):
            load_unreachable(self.root)

    def test_unreachable_not_a_gap(self):
        self.lasm("m.lasm", b"on x\n  [  0] ret\n")
        self.unreachable({"unreachable": {"swap": "no Lingo form"}})
        result = self.run_cli(["ret", "swap"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines(),
                         ["unreachable swap: no Lingo form",
                          "2 opcodes, 1 seen, 1 unreachable"])

    def test_seen_unreachable(self):
        self.lasm("m.lasm", b"on x\n  [  0] swap\n  [  1] ret\n")
        self.unreachable({"unreachable": {"swap": "no Lingo form"}})
        result = self.run_cli(["ret", "swap"])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("seen-unreachable swap", result.stdout.splitlines())

    def test_unknown_unreachable(self):
        self.lasm("m.lasm", b"on x\n  [  0] ret\n")
        self.unreachable({"unreachable": {"nosuch": "no Lingo form"}})
        result = self.run_cli(["ret"])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("unknown-unreachable nosuch", result.stdout.splitlines())

    def test_bad_opcodes_json(self):
        self.lasm("m.lasm", b"on x\n  [  0] ret\n")
        self.unreachable({"unreachable": {"swap": ""}})
        result = self.run_cli(["ret", "swap"])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("opcodes.json", result.stdout)

    def test_cli_no_lasm(self):
        result = self.run_cli(["ret"])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("no .lasm files", result.stdout)

    def test_cli_lasm_without_instructions(self):
        self.lasm("m.lasm", b"on x\nend\n")
        result = self.run_cli(["ret"])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("no instructions", result.stdout)


if __name__ == "__main__":
    unittest.main()
