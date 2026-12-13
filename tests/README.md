# Tests

The tests run `projectorrays` on Director movies and compare the decompiled scripts and warnings with approved output stored in the repository. The harness is plain Python 3 (standard library only).

Everything in `tests/` is under the 0BSD license (see `LICENSE`).

## Variant names

Folders under `files/` and `expected/` are named `d<version>-<platform>-<syntax>`, for example `d5-win-verbose`.

- Versions, in order: `d4 d4.0.4 d5 d6 d6.5 d7 d8 d8.5 d9 d10 d11 d11.5 d12`.
- Platforms: `win`, `mac`.
- Syntaxes: `verbose`, `dot`. Variants before `d7` must be `verbose`.
