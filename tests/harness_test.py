import unittest

from harness.variants import Variant, parse_variant, version_index


class VariantTests(unittest.TestCase):
    def test_parses_valid_variant(self):
        self.assertEqual(parse_variant("d8.5-mac-dot"), Variant("d8.5", "mac", "dot"))

    def test_rejects_unknown_version(self):
        for name in ("d3-win-verbose", "d13-win-verbose"):
            with self.assertRaises(ValueError):
                parse_variant(name)

    def test_rejects_unknown_platform_and_syntax(self):
        for name in ("d5-linux-verbose", "d5-win-lingo"):
            with self.assertRaises(ValueError):
                parse_variant(name)

    def test_rejects_dot_before_d7(self):
        with self.assertRaises(ValueError):
            parse_variant("d6-win-dot")
        self.assertEqual(parse_variant("d7-win-dot"), Variant("d7", "win", "dot"))

    def test_rejects_malformed(self):
        for name in ("d5-win", "d5_win_verbose", ""):
            with self.assertRaises(ValueError):
                parse_variant(name)

    def test_version_order(self):
        self.assertLess(version_index("d4"), version_index("d8.5"))
        self.assertLess(version_index("d8.5"), version_index("d9"))
        self.assertLess(version_index("d9"), version_index("d12"))

    def test_version_index_unknown(self):
        with self.assertRaises(ValueError):
            version_index("d3")


if __name__ == "__main__":
    unittest.main()
