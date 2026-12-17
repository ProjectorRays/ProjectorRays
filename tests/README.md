# Tests

The tests run `projectorrays` on Director movies and compare the decompiled scripts and warnings with approved output stored in the repository. The harness is plain Python 3 (standard library only).

Everything in `tests/` is under the 0BSD license (see `LICENSE`).

## Layout of a case

Each case is a folder under `cases/` in the test corpus:

```
cases/<case>/
  case.json                      description, version range, syntaxes, casts and members
  source/<syntax>/<cast>/<script>.ls|.lasm   the original Lingo for each script, in UTF-8
  files/<variant>/<movie>.dxr    the compiled movies (input files, never modified)
  expected/<variant>/<movie>.dxr/
    version.txt
    warnings.txt
    casts/<cast>/<script>.ls|.lasm
```

`expected/` mirrors `files/`: the approved output for `files/<variant>/<movie>` is in `expected/<variant>/<movie>/`. Input files can have the extensions `.dir .dxr .dcr .cst .cxt .cct`, in any case.

`movie` is the movie's file name, or `null` for a case with only external casts. A case with a movie needs at least one internal cast (`"external": false`), and a case without one cannot have any.

Each member has a `type`: `movie` (movie script), `behavior` (behavior; a score script before Director 6), `parent` (parent script; a score script in Director 4) or `member` (cast member script: a script attached to a non-script member, such as a button). The decompiler names the dump after the type, as `MovieScript`, `ScoreScript`/`BehaviorScript`, `ScoreScript`/`ParentScript` or `CastScript` `<number>`.

`syntaxes` must include `verbose` when the range starts before `d7`. A case should have `files/` and `expected/` for every variant it declares: each version in its range, on `win` and `mac`, in each syntax (`dot` only from `d7`), except `d4-win`, which no Director build makes.

A member may have a `canonical` text file, the expected decompiler output when the source spells something differently but compiles identically, or when correct output differs by Director version (for example `cast` before Director 5 and `member` from Director 5). It is either a file name, or an object mapping a version to a file name, which applies from that version up to the next key (for versions before the first key the `source` is used). Every named file must exist under `source/<syntax>/<cast>/` for each syntax.

Cast and member names in `case.json` must be printable ASCII without characters forbidden in Windows file names, because the decompiler writes them as raw bytes into file names. Non-ASCII bytes would give different dumps on Windows and Linux, and may make the Windows build fail, since it decodes file names as UTF-8.

## Variant names

Folders under `files/` and `expected/` are named `d<version>-<platform>-<syntax>`, for example `d5-win-verbose`.

- Versions, in order: `d4 d4.0.4 d5 d6 d6.5 d7 d8 d8.5 d9 d10 d11 d11.5 d12`.
- Platforms: `win`, `mac`.
- Syntaxes: `verbose`, `dot`. Variants before `d7` must be `verbose`.

## Running the tests

With CMake (tests are on by default for native builds, and need Python 3):

```
cmake -B build -G Ninja
cmake --build build
ctest --test-dir build --output-on-failure --no-tests=error
```

Movies added since the last configure are picked up when CMake re-runs, so run `cmake --build build` before `ctest`.

Each input file is its own test, named `<case>/<variant>/<file>`. `harness-self-test` runs the harness's own unit tests and `case-format` checks every `case.json` and folder layout.

Or run the script directly:

```
tests/run_tests.py --projectorrays build/projectorrays
tests/run_tests.py --projectorrays build/projectorrays --filter repeat
tests/run_tests.py --projectorrays build/projectorrays --input tests/data/cases/<case>/files/<variant>/<file>
```

Cross builds don't add tests by default. Use `-DPROJECTORRAYS_TESTS=ON` to add them; tests that run the executable then use `CMAKE_CROSSCOMPILING_EMULATOR`, if set.

The corpus is the `tests/data` submodule (the `test-corpus` repository). Clone with `--recurse-submodules`, or run `git submodule update --init`. To use another folder, configure with `-DPROJECTORRAYS_TEST_CORPUS=<folder>`. Without either, CMake warns that the corpus tests are left out.

## Regenerating approved output

After an intended change in decompiler output, regenerate the approved files:

```
tests/run_tests.py --projectorrays build/projectorrays --regenerate
```

This replaces each approved folder completely. Review the diff (`git -C tests/data diff`) before committing, and check that every change is intended.

## Source report

The authored source is the truth; approved output is only a snapshot. `source_report.py` compares each approved `.ls` with the source (or canonical) text named in `case.json`, and lists the ones that differ, which are decompiler bugs:

```
tests/source_report.py [--root DIR] [--filter SUBSTR] [--diff]
```

`--root` defaults to `tests/data`. Members are found in the dump by number. A line per problem:

- `differs <case>/<variant>/<input> <cast> #<member>`: the dump differs from the source; `--diff` adds the unified diff.
- `missing <case>/<variant>/<input> <cast> #<member>`: no dump for the member.
- `no-source <case>/<variant>/<input> <cast> #<member>`: the source or canonical file for the variant's syntax is absent.
- `wrong-type <case>/<variant>/<input> <cast> #<member> (found <file>)`: the member's dump has another script type than its `type`.
- `misplaced <case>/<variant>/<input> <cast> (found <folders>)`: the input has no dump folder named after the cast, only other ones.
- `unmatched <case>/<variant>/<input>`: the input is neither the movie nor an external cast.
- `unbuilt <case>/<variant>`: a declared variant has no `files/` or `expected/` folder; `unbuilt <case>/<variant>/<cast>`: the variant has no approved input for the cast (the movie for an internal cast).

Sources are UTF-8. Dumps are decoded in the character set their Director version stores script text in: MacRoman before D11, on Windows too, and UTF-8 from D11. This was measured with `put "é"` for D5–D10 on Windows and D5 on Mac (MacRoman, 0x8E), and for D11–D12 on Windows (UTF-8). The literals case confirms the two corners left: D4.0.4 on Windows stores MacRoman, and D11–D12 on Mac store UTF-8.

Both sides are normalized first (line ends, trailing whitespace, final newline); leading indentation counts. The last line is `<n> match, <n> differ, <n> missing, <n> unmatched, <n> no-source, <n> misplaced, <n> wrong-type, <n> unbuilt`. The exit code is 0 even when scripts differ, and 2 when a case is invalid or there are no cases (for example when the submodule is not checked out).

## Feature inventory and coverage

`inventory/<area>.json` in the corpus lists the Lingo features to cover: `{"area": "<area>", "entries": [...]}`. An entry has `name`, `kind` (`construct keyword command function property event constant operator`), `versions` (`min`, `max`), optional `note`, and a non-empty list of `forms`. A form has `id` (unique in its entry, without `/`), `verbose`, `dot` (required when the form's range reaches d7, absent otherwise; repeat the text if identical), optional `canonical_verbose` / `canonical_dot` (a string, or an object keyed by first version), optional `versions` (within the entry's range) and `script_type` (`movie behavior parent member`, default `movie`).

A case member links itself to forms with `"covers": ["<area>/<entry name>/<form id>", ...]`. A form is covered when a member of the form's `script_type` covers it, and that case's `versions` include the form's range and its `syntaxes` include `verbose`, and `dot` if the range reaches d7.

```
tests/coverage.py [--root DIR] [--check-format]
```

`--root` defaults to `tests/data`. It prints the source report's `unbuilt` lines (and the errors of any invalid case), one line per uncovered form (`uncovered <key>`) and per `covers` key that names no form, then `<n> forms, <n> covered, <n> unbuilt`, and exits 1 on any error, gap or unbuilt variant. It exits 2 when there is no `inventory/` folder, no inventory file, or no form in them. `--check-format` checks the inventory format only (this is the `inventory-format` ctest).

## Opcode coverage

The inventory only measures what it lists. `opcode_coverage.py` measures the corpus against the decompiler instead: every opcode in `src/lingodec/names.cpp` should appear in some approved `.lasm` dump.

```
tests/opcode_coverage.py [--root DIR] [--names FILE]
```

`--root` defaults to `tests/data` and `--names` to `src/lingodec/names.cpp`. It prints `unseen <name>` for each opcode no dump uses, `unknown <name> in <file>` for each instruction name that isn't a known opcode (the decompiler prints `unk<hex>` for those), then `<n> opcodes, <n> seen, <n> unreachable`.

Some opcodes no compiler output produces. The corpus lists them in `opcodes.json`, each with the evidence for it: `{"unreachable": {"<name>": "<reason>"}}`. A listed opcode prints `unreachable <name>: <reason>` instead of `unseen`, and isn't a gap. A listed name that isn't an opcode prints `unknown-unreachable <name>`, and a listed opcode that some dump uses prints `seen-unreachable <name>`, since the list is then stale.

It exits 0 when every opcode is seen or listed and nothing is unknown or stale, 1 otherwise, and 2 when the `.lasm` files hold no instructions (or there are none), the names can't be read, or `opcodes.json` isn't that shape or has an empty reason. Opcodes are matched by name, as the dumps print them, so the 8-, 16- and 32-bit operand forms of an opcode count as one. CTest runs it as `opcode-coverage` on a corpus that has an `opcodes.json`, so a case that stops producing an opcode, or a new opcode no case produces, fails the suite.

## Line coverage

`scripts/line-coverage.sh` shows which lines of `src/lingodec` the test suite runs. It configures `build-coverage` (Debug, `-DPROJECTORRAYS_COVERAGE=ON`), builds it, clears old counters, runs ctest, and has [gcovr](https://gcovr.com) print a table of each file's covered lines with the missing ranges, and a summary of lines, functions and branches. It also writes an HTML report with annotated source to `build-coverage/coverage/index.html`. It needs GCC on Linux, Ninja and gcovr (Arch: `pacman -S gcovr`). If `build-coverage` was configured with another generator, delete it first. It is a report, not a test, and it stops if a test fails. For another folder, run gcovr on the same build with another filter:

```
scripts/line-coverage.sh
gcovr --root . --filter 'src/director/' build-coverage
```

## Generated cases

`generate_cases.py` writes a case for each group of inventory forms that no hand-written case covers, as the coverage check counts it:

```
tests/generate_cases.py [--root DIR] [--max-members N]
```

Forms are grouped by area and version range into `cases/<area>-<min>-<max>/` (dots in versions become `_`; a group with more than `--max-members` members, default 150, continues in `-2`, `-3`, …). A case costs about the same to build whatever its size, so generated cases hold up to 150 members. Raising the limit does not refill or move members already placed in a case. Each case is a movie `GEN.dir` with one internal cast `Internal`, and one member per entry and script type, numbered from 1 in entry-name order when the case is first generated. After that a member keeps its case and number (matched by its `covers` keys): a new entry gets the next number in the first case of its group with room, or starts a new case, so only that case changes; a removed entry leaves a gap. A member whose range changes moves to its new group's case. The member is named after the entry, or `entry<number>` when the entry name is not a valid member name or is longer than 31 characters. Its source is `m<number>.ls`: the forms as statements, in form-id order, in `on test<number>` (movie script), `on new me` … `return me` (parent) or `on mouseUp me` (behavior, member); an `event` form is a whole handler. Dot sources are written when the range reaches d7. Forms with `canonical_verbose` or `canonical_dot` give the member a canonical file, `m<number>.canonical.ls`, or `m<number>.<version>.ls` per version key.

The generator is deterministic. It only writes `case.json` and `source/` of generated cases, and never `files/` or `expected/`. Any case named `<area>-<min>-<max>` or `<area>-<min>-<max>-<k>` (with real version names) counts as generated, so don't give a hand-written case such a name. A generated case that no longer has forms loses its `case.json` and `source/`; if it still holds built movies it is listed as `stale`, to delete by hand. It refuses to run on an invalid inventory. It prints `changed <case>: rebuild its movies` for each case whose sources changed (build those, then regenerate the approved output and run the source report), and `<n> cases, <n> changed`. Do not edit a generated case by hand: change the inventory and run the generator again.
