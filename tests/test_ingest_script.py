import unittest

from scripts.ingest_eval_blocks import month_windows


class MonthWindowTests(unittest.TestCase):
    def test_month_windows_are_contiguous_and_cover_exact_bounds(self):
        windows = month_windows("2025-07-01", "2026-07-01")

        self.assertEqual(len(windows), 12)
        self.assertEqual(windows[0], ("2025-07-01", "2025-08-01"))
        self.assertEqual(windows[-1], ("2026-06-01", "2026-07-01"))
        self.assertEqual([end for _, end in windows[:-1]], [start for start, _ in windows[1:]])

    def test_month_windows_preserve_partial_start_and_end_cutoffs(self):
        self.assertEqual(
            month_windows("2025-07-15", "2025-10-10"),
            [
                ("2025-07-15", "2025-08-01"),
                ("2025-08-01", "2025-09-01"),
                ("2025-09-01", "2025-10-01"),
                ("2025-10-01", "2025-10-10"),
            ],
        )

    def test_month_windows_reject_empty_or_reversed_bounds(self):
        with self.assertRaises(ValueError):
            month_windows("2026-07-01", "2026-07-01")
        with self.assertRaises(ValueError):
            month_windows("2026-08-01", "2026-07-01")
