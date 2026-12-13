#!/usr/bin/env bash
# Builds ProjectorRays with gcov instrumentation in build-coverage, runs the
# test suite, and reports the line coverage of src/lingodec with gcovr: a text
# table on stdout and an HTML report in build-coverage/coverage/index.html.
set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v gcovr >/dev/null; then
	echo "gcovr not found: install it (Arch: pacman -S gcovr)" >&2
	exit 2
fi

cmake -B build-coverage -G Ninja -DCMAKE_BUILD_TYPE=Debug -DPROJECTORRAYS_COVERAGE=ON
cmake --build build-coverage
# Counters add up across runs; start from zero so the report is this run's.
find build-coverage -name '*.gcda' -delete
ctest --test-dir build-coverage -j"$(nproc)" --output-on-failure --no-tests=error
mkdir -p build-coverage/coverage
gcovr --root . --filter 'src/lingodec/' -j --sort uncovered-number \
	--exclude-unreachable-branches --exclude-throw-branches \
	--txt - --txt-summary \
	--html-details build-coverage/coverage/index.html --html-title "LingoDec coverage" \
	build-coverage
