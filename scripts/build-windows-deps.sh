#!/usr/bin/env bash
# Build static Windows (mingw-w64, x86_64) versions of ProjectorRays'
# dependencies on Linux, for cross-compiling with cmake/mingw-w64-x86_64.cmake.
#
# Usage: scripts/build-windows-deps.sh [prefix]
#
# The prefix defaults to $PROJECTORRAYS_DEPS_PREFIX or
# ~/.local/x86_64-w64-mingw32. Requires x86_64-w64-mingw32-gcc, cmake, ninja,
# make, curl, and the Boost headers in /usr/include/boost.
#
# Versions and checksums match MSYS2's mingw-w64 packages, which CI uses.

set -euo pipefail

HOST=x86_64-w64-mingw32
PREFIX="${1:-${PROJECTORRAYS_DEPS_PREFIX:-$HOME/.local/$HOST}}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOOLCHAIN="$REPO_ROOT/cmake/mingw-w64-x86_64.cmake"

ZLIB_VERSION=1.4
ZLIB_URL="https://github.com/madler/zlib/releases/download/v$ZLIB_VERSION/zlib-$ZLIB_VERSION.tar.xz"
ZLIB_SHA256=4f11c512053d7bab8d9e9b89bde3575add3e4c50a383b42ef6cb837035fc5a7c

MPG123_VERSION=1.33.7
MPG123_URL="https://sourceforge.net/projects/mpg123/files/mpg123/$MPG123_VERSION/mpg123-$MPG123_VERSION.tar.bz2"
MPG123_SHA256=31d0e35a4ca567ec9b5ebda6c3062bb4435d6d3eacd6ef0d95cadd7854dc03ee

for tool in "$HOST-gcc" "$HOST-g++" cmake ninja make curl tar; do
	command -v "$tool" >/dev/null || { echo "error: $tool not found" >&2; exit 1; }
done
[ -f /usr/include/boost/format.hpp ] || { echo "error: Boost headers not found in /usr/include/boost" >&2; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
JOBS="$(nproc)"
mkdir -p "$PREFIX/include" "$PREFIX/lib"

# download <url> <sha256> <file>: download into $WORK and verify the checksum.
download() {
	curl -fL --retry 3 -o "$WORK/$3" "$1"
	echo "$2  $WORK/$3" | sha256sum -c --quiet - || { echo "error: checksum mismatch for $3" >&2; exit 1; }
}

echo "==> zlib $ZLIB_VERSION"
download "$ZLIB_URL" "$ZLIB_SHA256" zlib.tar.xz
mkdir "$WORK/zlib" && tar -xf "$WORK/zlib.tar.xz" -C "$WORK/zlib" --strip-components=1
cmake -S "$WORK/zlib" -B "$WORK/zlib-build" -G Ninja \
	--toolchain "$TOOLCHAIN" \
	-DCMAKE_BUILD_TYPE=Release \
	-DCMAKE_INSTALL_PREFIX="$PREFIX" \
	-DZLIB_BUILD_SHARED=OFF \
	-DZLIB_BUILD_STATIC=ON \
	-DZLIB_BUILD_TESTING=OFF \
	-DZLIB_BUILD_MINIZIP=OFF
cmake --build "$WORK/zlib-build"
cmake --install "$WORK/zlib-build"
# zlib names its static library libzs.a on Windows; FindZLIB looks for libz.a.
if [ -f "$PREFIX/lib/libzs.a" ] && [ ! -f "$PREFIX/lib/libz.a" ]; then
	cp "$PREFIX/lib/libzs.a" "$PREFIX/lib/libz.a"
fi

echo "==> mpg123 $MPG123_VERSION"
download "$MPG123_URL" "$MPG123_SHA256" mpg123.tar.bz2
mkdir "$WORK/mpg123" && tar -xf "$WORK/mpg123.tar.bz2" -C "$WORK/mpg123" --strip-components=1
mkdir "$WORK/mpg123-build"
(
	cd "$WORK/mpg123-build"
	"$WORK/mpg123/configure" \
		--host="$HOST" \
		--prefix="$PREFIX" \
		--enable-static \
		--disable-shared \
		--disable-components \
		--enable-libmpg123
	make -j"$JOBS"
	make install
)

echo "==> Boost headers"
# Only the header-only boost::format is used; link the system headers.
ln -sfn /usr/include/boost "$PREFIX/include/boost"

echo
echo "Done. Windows dependencies are in $PREFIX"
