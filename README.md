# ProjectorRays Shockwave Decompiler

[![Discord](https://img.shields.io/discord/1018389040350896179?label=discord&logo=discord)](https://discord.gg/yCfAraZx5E)

ProjectorRays is a decompiler for [Adobe Shockwave](https://en.wikipedia.org/wiki/Adobe_Shockwave) and [Adobe Director](https://en.wikipedia.org/wiki/Adobe_Director) (formerly known as Macromedia Shockwave and Macromedia Director, and not to be confused with [Shockwave Flash](https://en.wikipedia.org/wiki/Adobe_Flash)).

Director was released in 1987, and it quickly became the world's leading multimedia platform. Beginning in 1995, Director movies could be published as DCR files and played on the web with the Shockwave plugin. Over the years, the platform was used for countless CD-ROM and web games, before being fully discontinued in 2019.

Nowadays, Shockwave games are unplayable on the modern web, and their original source code is often lost or unavailable. ProjectorRays can take a published game, reconstruct its [Lingo](https://en.wikipedia.org/wiki/Lingo_(programming_language)) source code, and generate editable project files to aid preservation efforts.

If you have a DCR (published Shockwave movie) or DXR (protected Director movie), ProjectorRays can generate a DIR (editable Director movie).

If you have a CCT (published Shockwave cast) or CXT (protected Director cast), ProjectorRays can generate a CST (editable Director cast).

ProjectorRays is a work in progress. If you run into any issues, please report them on the [issue tracker](https://github.com/ProjectorRays/ProjectorRays/issues).

## How do I use it?

ProjectorRays takes a movie/cast file, or a directory containing multiple of them. It creates an unprotected/decompressed version of the input file(s) with the source code restored. The outputted file(s) can then be opened in Director.

### Windows

Windows builds are available on the [releases page](https://github.com/ProjectorRays/ProjectorRays/releases).

To use it, drag and drop a movie/cast file (or a folder containing multiple of them) onto projectorrays-0.2.0.exe.

To use ProjectorRays on the command line, run `projectorrays-0.2.0.exe decompile <input path>`.

### *nix

Build ProjectorRays from source (see below), then run `./build/projectorrays decompile <input path>`.

## Building from source

Install CMake 3.21 or later, Ninja (optional), Boost 1.72.0 or later, mpg123, and zlib. Then pick a build type. Each one uses its own build directory, so you can keep several side by side.

**Development build:**

```
cmake -B build -G Ninja
cmake --build build
```

**Release build** (only when building a release tag):

```
cmake -B build-release -G Ninja -DPROJECTORRAYS_RELEASE=ON
cmake --build build-release
```

**Debug build** (with AddressSanitizer):

```
cmake -B build-debug -G Ninja -DCMAKE_BUILD_TYPE=Debug -DPROJECTORRAYS_ASAN=ON
cmake --build build-debug
```

AddressSanitizer isn't available with MinGW, so leave out `-DPROJECTORRAYS_ASAN=ON` on Windows.

To run the tests, build, then run `ctest --test-dir build --output-on-failure --no-tests=error`. Tests need Python 3.

### Cross-compiling for Windows

You can build the Windows executable on Linux with mingw-w64. Install the `x86_64-w64-mingw32` GCC toolchain, CMake, Ninja, make, and the Boost headers, then build the Windows versions of zlib and mpg123 (installed to `~/.local/x86_64-w64-mingw32` by default):

```
scripts/build-windows-deps.sh
cmake -B build-windows -G Ninja --toolchain cmake/mingw-w64-x86_64.cmake
cmake --build build-windows
```

This is meant for development. Official Windows releases are built by CI with MSYS2.

## Credits

ProjectorRays is written by [Debby Servilla](https://github.com/djsrv), based on the [disassembler](https://github.com/Brian151/OpenShockwave/blob/50b3606809b3c8dad13ee41ae20bcbfa70eb3606/tools/lscrtoscript/js/projectorrays.js) by [Anthony Kleine](https://github.com/tomysshadow).

This could not exist without the reverse-engineering work of the [Earthquake Project](https://github.com/Earthquake-Project), the [Just Solve the File Format Problem wiki](http://fileformats.archiveteam.org/wiki/Lingo_bytecode), and the [ScummVM Director engine team](https://www.scummvm.org/credits/#:~:text=Director:).

The projector icon is by [DangerouslySlowCat](https://twitter.com/DangerSlowCat).

## License

ProjectorRays is licensed under the Mozilla Public License 2.0.
