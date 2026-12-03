from itertools import product
import unittest

from coverage_bounds import bounded_decisions


class CoverageBoundsTests(unittest.TestCase):
    def test_bounds_match_all_possible_completions_with_overlapping_windows(self):
        # The short and long windows share the same missing requests. Enumerate
        # the actual joint possibilities; do not assume independent windows.
        for early_errors, late_errors in product(range(3), repeat=2):
            for early_missing, late_missing in product(range(3), repeat=2):
                buckets = [{"total": 2, "errors": e} for e in (early_errors, late_errors)]
                counts = [2 + early_missing, 2 + late_missing]
                firing = {
                    2 * (late_errors + b) >= counts[1]
                    and 2 * (early_errors + a + late_errors + b) >= sum(counts)
                    for a in range(early_missing + 1) for b in range(late_missing + 1)
                }
                expected = "indeterminate" if len(firing) == 2 else "firing" if True in firing else "clear"
                self.assertEqual(bounded_decisions(buckets, counts, 1, 2, "0.5", 1), ["warmup", expected])

    def test_missing_or_zero_volume_remains_unknown_without_evidence(self):
        self.assertEqual(bounded_decisions([{"total": 0, "errors": 0}], [0], 1, 1, "0.99", 1),
                         ["indeterminate"])
        self.assertEqual(bounded_decisions([{"total": 0, "errors": 0}], [20], 1, 1, "0.99", 1),
                         ["indeterminate"])

    def test_reconciles_independent_counts(self):
        with self.assertRaisesRegex(ValueError, "impossible"):
            bounded_decisions([{"total": 11, "errors": 0}], [10], 1, 1, "0.99", 1)
