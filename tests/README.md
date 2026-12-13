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

The movie tests and `case-format` run on the corpus folder given with `-DPROJECTORRAYS_TEST_CORPUS=<folder>`; without one, only `harness-self-test` runs.

## Regenerating approved output

After an intended change in decompiler output, regenerate the approved files:

```
tests/run_tests.py --projectorrays build/projectorrays --regenerate
```

This replaces each approved folder completely. Review the diff (`git -C tests/data diff`) before committing, and check that every change is intended.
