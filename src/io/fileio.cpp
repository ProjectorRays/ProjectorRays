/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

#include <iostream>
#include <fstream>

#include <boost/format.hpp>

#include "io/fileio.h"
#include "common/stream.h"

namespace IO {

bool readFile(const std::filesystem::path &path, std::vector<uint8_t> &buf) {
	std::ifstream f;
	f.open(path, std::ios::in | std::ios::binary);

	if (f.fail())
		return false;

	f.seekg(0, std::ios::end);
	auto fileSize = f.tellg();
	f.seekg(0, std::ios::beg);
	buf.resize(fileSize);
	f.read((char *)buf.data(), fileSize);
	f.close();

	return true;
}

void writeFile(const std::filesystem::path &path, const std::string &contents) {
	std::ofstream f;
	f.open(path, std::ios::out | std::ios::binary);
	f << contents;
	f.close();
}

void writeFile(const std::filesystem::path &path, const uint8_t *contents, size_t size) {
	std::ofstream f;
	f.open(path, std::ios::out | std::ios::binary);
	f.write((char *)contents, size);
	f.close();
}

void writeFile(const std::filesystem::path &path, const Common::BufferView &view) {
	writeFile(path, view.data(), view.size());
}

static bool isValidUTF8(const std::string &str) {
	size_t i = 0;
	while (i < str.size()) {
		uint8_t lead = str[i++];
		if (lead < 0x80)
			continue;

		int trailCount;
		// The range of the first trail byte excludes overlong forms, surrogates and values above U+10FFFF.
		uint8_t min = 0x80, max = 0xBF;
		if (lead >= 0xC2 && lead <= 0xDF) {
			trailCount = 1;
		} else if (lead >= 0xE0 && lead <= 0xEF) {
			trailCount = 2;
			if (lead == 0xE0)
				min = 0xA0;
			else if (lead == 0xED)
				max = 0x9F;
		} else if (lead >= 0xF0 && lead <= 0xF4) {
			trailCount = 3;
			if (lead == 0xF0)
				min = 0x90;
			else if (lead == 0xF4)
				max = 0x8F;
		} else {
			return false;
		}

		for (; trailCount > 0; trailCount--) {
			if (i >= str.size())
				return false;
			uint8_t trail = str[i++];
			if (trail < min || trail > max)
				return false;
			min = 0x80;
			max = 0xBF;
		}
	}
	return true;
}

std::string cleanFileName(const std::string &fileName) {
	// Names from before Director 11 are in a legacy encoding such as MacRoman or Shift-JIS,
	// but macOS and Windows only accept file names in valid UTF-8. The encoding isn't known here,
	// so write the bytes in hex.
	bool escapeBytes = !isValidUTF8(fileName);

	// Replace any characters that are forbidden in a Windows file name
	// https://docs.microsoft.com/en-us/windows/win32/fileio/naming-a-file

	std::string res;
	for (char ch : fileName) {
		switch (ch) {
		case '<':
		case '>':
		case ':':
		case '"':
		case '/':
		case '\\':
		case '|':
		case '?':
		case '*':
			res += '_';
			break;
		default:
			if (escapeBytes && (uint8_t)ch >= 0x80) {
				res += (boost::format("%%%02X") % (int)(uint8_t)ch).str();
			} else {
				res += ch;
			}
			break;
		}
	}
	return res;
}

} // namespace IO
