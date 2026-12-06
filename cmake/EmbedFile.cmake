# Generates a C header embedding a file as a byte array, in the same
# format as `xxd -i`.
#
# Usage: cmake -DINPUT=<file> -DOUTPUT=<header> -DSYMBOL=<name> -P EmbedFile.cmake
#
# Defines `unsigned char <SYMBOL>[]` and `unsigned int <SYMBOL>_len`.

file(READ "${INPUT}" hex HEX)
string(LENGTH "${hex}" hex_length)
math(EXPR byte_count "${hex_length} / 2")

# Turn "3b20..." into "0x3b, 0x20, ...". It all goes on one line,
# which compilers don't mind.
string(REGEX REPLACE "([0-9a-f][0-9a-f])" "0x\\1, " bytes "${hex}")
string(REGEX REPLACE ", $" "" bytes "${bytes}")

file(WRITE "${OUTPUT}.tmp"
	"unsigned char ${SYMBOL}[] = {\n  ${bytes}\n};\n"
	"unsigned int ${SYMBOL}_len = ${byte_count};\n")

# Only touch the header if it changed, to avoid needless rebuilds.
file(COPY_FILE "${OUTPUT}.tmp" "${OUTPUT}" ONLY_IF_DIFFERENT)
file(REMOVE "${OUTPUT}.tmp")
