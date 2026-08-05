"""Stats Engine seam additions: condense_stats for the composer/judge context.

The full stats table is deterministic and rendered in the report; the LLM
context gets a condensed view (top labels only) so real borough baselines
(182 labels) don't blow the token budget. Condensing is structure-preserving:
for small sets it returns the input unchanged.
"""

from __future__ import annotations

import unittest
import pathlib
import tempfile

from blockbrief import ingest
from blockbrief.stats import condense_stats, top_facts
from blockbrief.brief import PlaceKey
from blockbrief.stats import snapshot_stats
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

    def test_zip_benchmarks_capped_to_top_six_in_condensed_view(self):
        stats = dict(RICH_STATS)
        stats["zip_benchmarks"] = {
            "zip_code": "11217",
            "labels": {f"L{i:02d}": {"zip_count": 100 - i, "zip_rank": i + 1, "zip_total": 10} for i in range(10)},
        }

        condensed = condense_stats(stats)

        self.assertEqual(len(condensed["zip_benchmarks"]["labels"]), 6)
        self.assertEqual(condensed["zip_benchmarks"]["labels"]["L00"]["zip_count"], 100)
        self.assertNotIn("L06", condensed["zip_benchmarks"]["labels"])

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


class ZipBenchmarksPassthroughTests(unittest.TestCase):
    def test_snapshot_stats_exposes_manifest_zip_benchmarks(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        snapshot = root / "snapshot.jsonl"
        ingest.upsert_records(str(snapshot), [])
        ingest.write_manifest(
            str(root / "manifest.json"),
            {
                "snapshot_date": "2026-07-01",
                "version": "bench-1",
                "model_version": "m",
                "source_files": ["snapshot.jsonl"],
                "place": {
                    "housing_units": 1000,
                    "zip_benchmarks": {
                        "zip_code": "11217",
                        "borough": "BK",
                        "labels": {"HEAT/HOT WATER": {"zip_count": 5, "zip_rank": 1, "zip_total": 10, "borough_share": 0.004}},
                    },
                },
                "baselines": {"window_months": 12, "BK": {"housing_units": 100000, "datasets": {"311": {"total": 1200, "by_label": {}}}}},
            },
        )

        stats = snapshot_stats(PlaceKey(zip_code="11217", community_district="BK06"), str(root / "manifest.json"))

        self.assertEqual(stats["zip_benchmarks"]["labels"]["HEAT/HOT WATER"]["zip_rank"], 1)
