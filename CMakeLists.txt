cmake_minimum_required(VERSION 3.21)

# The version here is the single source of truth. CI checks that release
# tags (vX.Y.Z) match it. After a release, bump it to the next version.
project(ProjectorRays VERSION 0.2.1 LANGUAGES CXX)

option(PROJECTORRAYS_RELEASE "Build an official release (version string without -pre-<sha>)" OFF)
option(PROJECTORRAYS_ASAN "Build with AddressSanitizer" OFF)
option(PROJECTORRAYS_COVERAGE "Build with gcov instrumentation (GCC only)" OFF)

if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
	set(CMAKE_BUILD_TYPE MinSizeRel CACHE STRING "Build type" FORCE)
endif()

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

# Dependencies

if(MINGW)
	# The Windows .exe must be self-contained. MSYS2 installs both static
	# libraries (libz.a) and DLL import libraries (libz.dll.a); only accept
	# the static ones. (Linker -static doesn't help, because CMake passes
	# the full path of the library it found.)
	set(CMAKE_FIND_LIBRARY_SUFFIXES .a)
	set(ZLIB_USE_STATIC_LIBS ON)
endif()

# Only header-only Boost libraries are used. If Boost's CMake package files
# aren't available (e.g. when cross-compiling), fall back to the headers.
find_package(Boost 1.72 QUIET CONFIG)
if(NOT Boost_FOUND)
	find_path(BOOST_INCLUDE_DIR boost/format.hpp REQUIRED)
	add_library(Boost::headers INTERFACE IMPORTED)
	set_target_properties(Boost::headers PROPERTIES INTERFACE_INCLUDE_DIRECTORIES "${BOOST_INCLUDE_DIR}")
	message(STATUS "Using Boost headers from ${BOOST_INCLUDE_DIR}")
endif()
find_package(ZLIB REQUIRED)
# mpg123 doesn't ship CMake package files, so find it directly.
find_path(MPG123_INCLUDE_DIR mpg123.h REQUIRED)
find_library(MPG123_LIBRARY NAMES mpg123 libmpg123 REQUIRED)
add_library(mpg123::mpg123 UNKNOWN IMPORTED)
set_target_properties(mpg123::mpg123 PROPERTIES
	IMPORTED_LOCATION "${MPG123_LIBRARY}"
	INTERFACE_INCLUDE_DIRECTORIES "${MPG123_INCLUDE_DIR}"
)
if(WIN32)
	# mpg123 uses shlwapi on Windows. Attaching it here keeps it after
	# mpg123 on the link line, which static linking requires.
	set_property(TARGET mpg123::mpg123 APPEND PROPERTY INTERFACE_LINK_LIBRARIES shlwapi)
endif()

# Version information

find_package(Git QUIET)
set(PROJECTORRAYS_GIT_SHA "unknown")
if(GIT_FOUND)
	execute_process(
		COMMAND "${GIT_EXECUTABLE}" rev-parse --short HEAD
		WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}"
		OUTPUT_VARIABLE PROJECTORRAYS_GIT_SHA
		OUTPUT_STRIP_TRAILING_WHITESPACE
		ERROR_QUIET
	)
endif()

# Common settings for all targets

add_library(projectorrays_options INTERFACE)
target_compile_options(projectorrays_options INTERFACE -Wall -Wextra)
# Float reading/writing (stream.cpp, handler.cpp) type-puns through pointer
# casts, which is undefined behavior that optimizers may miscompile.
# Remove this once that code uses std::memcpy or std::bit_cast instead.
target_compile_options(projectorrays_options INTERFACE -fno-strict-aliasing)
target_include_directories(projectorrays_options INTERFACE "${CMAKE_CURRENT_SOURCE_DIR}/src")

if(PROJECTORRAYS_ASAN)
	if(MINGW)
		message(FATAL_ERROR "AddressSanitizer is not supported with MinGW. Use a Linux build instead.")
	endif()
	target_compile_options(projectorrays_options INTERFACE -fsanitize=address -fno-omit-frame-pointer)
	target_link_options(projectorrays_options INTERFACE -fsanitize=address)
endif()

# Line coverage for scripts/line-coverage.sh, which reports it with gcovr.
if(PROJECTORRAYS_COVERAGE)
	if(NOT CMAKE_CXX_COMPILER_ID STREQUAL "GNU" OR MINGW)
		message(FATAL_ERROR "Line coverage needs GCC on Linux")
	endif()
	target_compile_options(projectorrays_options INTERFACE --coverage)
	target_link_options(projectorrays_options INTERFACE --coverage)
endif()

# Font maps, embedded as byte arrays (replaces xxd)

set(FONTMAP_NAMES D6 D7 D8 D8_5 D9 D10 D11 D11_5)
set(FONTMAP_HEADERS "")
foreach(name IN LISTS FONTMAP_NAMES)
	set(input "${CMAKE_CURRENT_SOURCE_DIR}/fontmaps/fontmap_${name}.txt")
	set(output "${CMAKE_CURRENT_BINARY_DIR}/generated/fontmaps/fontmap_${name}.h")
	add_custom_command(
		OUTPUT "${output}"
		COMMAND "${CMAKE_COMMAND}"
			-DINPUT=${input}
			-DOUTPUT=${output}
			-DSYMBOL=fontmaps_fontmap_${name}_txt
			-P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/EmbedFile.cmake"
		DEPENDS "${input}" "${CMAKE_CURRENT_SOURCE_DIR}/cmake/EmbedFile.cmake"
		COMMENT "Embedding fontmap_${name}.txt"
		VERBATIM
	)
	list(APPEND FONTMAP_HEADERS "${output}")
endforeach()

# Libraries

add_library(projectorrays_common STATIC
	src/common/codewriter.cpp
	src/common/json.cpp
	src/common/log.cpp
	src/common/stream.cpp
	src/common/util.cpp
)
target_link_libraries(projectorrays_common PUBLIC projectorrays_options Boost::headers)

# LingoDec is also used by ScummVM, so keep it free of Director and IO code.
add_library(lingodec STATIC
	src/lingodec/ast.cpp
	src/lingodec/context.cpp
	src/lingodec/handler.cpp
	src/lingodec/names.cpp
	src/lingodec/script.cpp
)
target_link_libraries(lingodec PUBLIC projectorrays_common)

add_library(projectorrays_director STATIC
	src/director/castmember.cpp
	src/director/chunk.cpp
	src/director/dirfile.cpp
	src/director/fontmap.cpp
	src/director/guid.cpp
	src/director/sound.cpp
	src/director/subchunk.cpp
	src/director/util.cpp
	src/io/fileio.cpp
	src/io/options.cpp
	${FONTMAP_HEADERS}
)
target_include_directories(projectorrays_director PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/generated")
target_compile_definitions(projectorrays_director PRIVATE
	VERSION_NUMBER=${PROJECT_VERSION}
	GIT_SHA=${PROJECTORRAYS_GIT_SHA}
	$<$<BOOL:${PROJECTORRAYS_RELEASE}>:RELEASE_BUILD>
)
target_link_libraries(projectorrays_director PUBLIC lingodec ZLIB::ZLIB mpg123::mpg123)

# Executable

add_executable(projectorrays src/main.cpp)
target_link_libraries(projectorrays PRIVATE projectorrays_director)

# Strip optimized builds, like the old Makefile did.
target_link_options(projectorrays PRIVATE $<$<CONFIG:MinSizeRel,Release>:-s>)

if(MINGW)
	# Ship a single self-contained .exe.
	target_link_options(projectorrays PRIVATE -static -static-libgcc -static-libstdc++)
endif()

# Tests

if(CMAKE_CROSSCOMPILING)
	set(PROJECTORRAYS_TESTS_DEFAULT OFF)
else()
	set(PROJECTORRAYS_TESTS_DEFAULT ON)
endif()
option(PROJECTORRAYS_TESTS "Add the test suite (needs Python 3)" ${PROJECTORRAYS_TESTS_DEFAULT})
set(PROJECTORRAYS_TEST_CORPUS "" CACHE PATH "Folder of test cases (same layout as tests/); defaults to the tests/data submodule")

if(PROJECTORRAYS_TESTS)
	find_package(Python3 3.8 COMPONENTS Interpreter)
	if(Python3_Interpreter_FOUND)
		enable_testing()
		add_subdirectory(tests)
	else()
		message(WARNING "Python 3 not found; tests are disabled.")
	endif()
endif()
