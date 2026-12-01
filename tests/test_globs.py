import unittest

from scripts.fablify.globs import match


class GlobTests(unittest.TestCase):
    def test_match_posix_segments(self):
        for path, pattern, expected in [
            ("tests/test_calc.py", "tests/**", True),
            ("tests/unit/test_calc.py", "tests/**", True),
            ("tests", "tests/**", True),
            ("src/test_calc.py", "tests/**", False),
            ("calc_test.py", "**/*_test.*", True),
            ("src/unit/calc_test.py", "**/*_test.*", True),
            ("src/unit/calc_test.py", "*_test.*", False),
            ("src/a.py", "src/?.py", True),
            ("src/ab.py", "src/?.py", False),
            ("src/unit/a.py", "src/?.py", False),
            ("src/a.py", "src/**/a.py", True),
            ("src/unit/a.py", "src/**/a.py", True),
        ]:
            with self.subTest(path=path, pattern=pattern):
                self.assertEqual(match(path, pattern), expected)
