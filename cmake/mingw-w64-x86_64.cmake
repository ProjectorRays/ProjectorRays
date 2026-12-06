# Cross-compile 64-bit Windows executables from Linux with mingw-w64.
#
#   scripts/build-windows-deps.sh
#   cmake -B build-windows -G Ninja --toolchain cmake/mingw-w64-x86_64.cmake
#   cmake --build build-windows
#
# Windows builds of zlib and mpg123 are looked up in PROJECTORRAYS_DEPS_PREFIX
# (default: ~/.local/x86_64-w64-mingw32), where build-windows-deps.sh puts them.
# Official releases are still built by CI with MSYS2 MINGW64.

set(CMAKE_SYSTEM_NAME Windows)
set(CMAKE_SYSTEM_PROCESSOR x86_64)

set(TOOLCHAIN_PREFIX x86_64-w64-mingw32)
set(CMAKE_C_COMPILER ${TOOLCHAIN_PREFIX}-gcc)
set(CMAKE_CXX_COMPILER ${TOOLCHAIN_PREFIX}-g++)
set(CMAKE_RC_COMPILER ${TOOLCHAIN_PREFIX}-windres)

if(NOT PROJECTORRAYS_DEPS_PREFIX)
	if(DEFINED ENV{PROJECTORRAYS_DEPS_PREFIX})
		set(PROJECTORRAYS_DEPS_PREFIX "$ENV{PROJECTORRAYS_DEPS_PREFIX}")
	else()
		set(PROJECTORRAYS_DEPS_PREFIX "$ENV{HOME}/.local/${TOOLCHAIN_PREFIX}")
	endif()
endif()
# Make it visible to try_compile projects too.
list(APPEND CMAKE_TRY_COMPILE_PLATFORM_VARIABLES PROJECTORRAYS_DEPS_PREFIX)

# Search only the mingw sysroot and the deps prefix for libraries and
# headers, never the Linux system, but run host programs normally.
set(CMAKE_FIND_ROOT_PATH /usr/${TOOLCHAIN_PREFIX} "${PROJECTORRAYS_DEPS_PREFIX}")
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)
