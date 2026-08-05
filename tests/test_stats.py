"""Stats Engine seam additions: condense_stats for the composer/judge context.

The full stats table is deterministic and rendered in the report; the LLM
context gets a condensed view (top labels only) so real borough baselines
(182 labels) don't blow the token budget. Condensing is structure-preserving:
for small sets it returns the input unchanged.
"""

from __future__ import annotations

import unittest

from blockbrief.stats import condense_stats, top_facts
from tests.support import RICH_STATS


def _big_stats() -> dict:
    import copy

    stats = copy.deepcopy(RICH_STATS)
    stats["windows"]["12m"]["by_label"] = {f"LABEL {i:02d}": 100 - i for i in range(50)}
    stats["baseline"]["by_label"] = {
        f"311:LABEL {i:02d}": {"expected": 10.0, "actual": 1, "lift": 0.1} for i in range(50)
    }
    return stats


class CondenseStatsTests(unittest.TestCase):
    def test_small_stats_pass_through_unchanged(self):
        self.assertEqual(condense_stats(RICH_STATS), RICH_STATS)

    def test_top_labels_cap_windows_and_baseline(self):
        condensed = condense_stats(_big_stats(), max_labels=10)

        self.assertEqual(len(condensed["windows"]["12m"]["by_label"]), 10)
        self.assertEqual(len(condensed["baseline"]["by_label"]), 10)
        self.assertEqual(condensed["windows"]["12m"]["by_label"]["LABEL 00"], 100)
        self.assertEqual(condensed["windows"]["12m"]["by_label"]["LABEL 09"], 91)
        self.assertNotIn("LABEL 10", condensed["windows"]["12m"]["by_label"])

    def test_non_label_keys_preserved(self):
        condensed = condense_stats(_big_stats(), max_labels=5)

        self.assertEqual(condensed["total_records"], RICH_STATS["total_records"])
        self.assertEqual(condensed["by_dataset"], RICH_STATS["by_dataset"])
        self.assertEqual(condensed["baseline"]["by_dataset"], RICH_STATS["baseline"]["by_dataset"])
        self.assertEqual(condensed["monthly_trend"], RICH_STATS["monthly_trend"])

    def test_window_and_baseline_labels_stay_consistent(self):
        condensed = condense_stats(_big_stats(), max_labels=7)

        window_labels = set(condensed["windows"]["12m"]["by_label"])
        baseline_labels = {key.split(":", 1)[1] for key in condensed["baseline"]["by_label"]}
        self.assertEqual(window_labels, baseline_labels)


class TopFactsTests(unittest.TestCase):
    def test_top_facts_rank_by_count_and_carry_exact_counts_and_lift(self):
        facts = top_facts(RICH_STATS, n=3)

        self.assertEqual(
            [fact["label"] for fact in facts],
            ["HEAT/HOT WATER", "RODENT", "NOISE"],
        )
        self.assertEqual(facts[0]["count"], 5)
        self.assertEqual(facts[0]["lift"], 2.08)

    def test_top_facts_returns_none_lift_when_unbaselined(self):
        stats = {
            "windows": {"12m": {"by_label": {"HEAT/HOT WATER": 5, "MYSTERY": 2}}},
            "baseline": {"by_label": {"311:HEAT/HOT WATER": {"lift": 2.08}}},
        }

        facts = top_facts(stats, n=5)
        self.assertEqual(facts[0]["lift"], 2.08)
        self.assertIsNone(facts[1]["lift"])
