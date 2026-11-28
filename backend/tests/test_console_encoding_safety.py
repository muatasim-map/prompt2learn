"""Regression coverage for Windows console encodings in render workers."""

import io
import sys
import unittest
from pathlib import Path



from p2l.core.console_io import safe_print  # noqa: E402


class ConsoleEncodingSafetyTests(unittest.TestCase):
    def test_unicode_diagnostics_do_not_crash_a_cp1252_worker(self):
        raw = io.BytesIO()
        console = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")

        safe_print("[REPL] Fix applied: replaced Checkmark with ✓", file=console)
        console.flush()

        rendered = raw.getvalue().decode("cp1252")
        self.assertIn("Fix applied", rendered)
        self.assertIn("\\u2713", rendered)


if __name__ == "__main__":
    unittest.main()
