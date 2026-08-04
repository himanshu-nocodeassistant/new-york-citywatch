"""Primary seam: generate_brief(place_key, snapshot_manifest) -> Brief.

These tests read like specifications: "given a rich block fixture, the brief
contains only findings whose citations resolve" and "given a quiet block, the
brief contains caveats and no confident findings."
"""

import unittest

from blockbrief.brief import PlaceKey
from blockbrief.pipeline import generate_brief
from tests.support import (
    QUIET_COMPOSE,
    RICH_COMPOSE,
    SPANNING_COMPOSE,
    FakeLlm,
    load_records,
    quiet_place,
    rich_place,
)

RICH_MANIFEST = "fixtures/manifests/rich_block.json"
QUIET_MANIFEST = "fixtures/manifests/quiet_block.json"
SPANNING_MANIFEST = "fixtures/manifests/spanning_block.json"
EDGE_MANIFEST = "fixtures/manifests/edge_block.json"
EMPTY_MANIFEST = "fixtures/manifests/empty_block.json"
NO_BASELINE_MANIFEST = "fixtures/manifests/no_baseline_block.json"
RICH_RECORDS = "fixtures/rich_block.jsonl"
QUIET_RECORDS = "fixtures/quiet_block.jsonl"


def _citations_resolve(brief, records_path):
    records = load_records(records_path)
    for finding in brief.findings:
        for ref in finding.evidence_refs:
            if not any(
                r["dataset"] == ref.dataset
                and r["row_id"] == ref.row_id
                and ref.snippet in r["description"]
                for r in records
            ):
                return False
    return True


class RichBlockBriefTests(unittest.TestCase):
    def test_rich_block_yields_verifiable_brief_with_confident_findings(self):
        brief = generate_brief(rich_place(), RICH_MANIFEST, FakeLlm(compose_response=RICH_COMPOSE))

        self.assertGreaterEqual(len(brief.findings), 3)
        self.assertTrue(all(f.confidence in {"Strong", "Moderate"} for f in brief.findings))
        self.assertTrue(_citations_resolve(brief, RICH_RECORDS))
        self.assertTrue(brief.caveats)
        self.assertGreaterEqual(brief.snapshot_table["total_records"], 10)
        self.assertTrue(brief.summary)


class QuietBlockBriefTests(unittest.TestCase):
    def test_quiet_block_yields_caveats_and_no_confident_findings(self):
        brief = generate_brief(quiet_place(), QUIET_MANIFEST, FakeLlm(compose_response=QUIET_COMPOSE))

        self.assertEqual([f for f in brief.findings if f.confidence in {"Strong", "Moderate"}], [])
        self.assertTrue(brief.caveats)
        self.assertTrue(brief.summary)


# Hand-checked by counting the 13 fixture rows by dataset/label/date and
# working the baseline arithmetic on paper: borough share = 1000/100000 =
# 1%, expected = borough total * 0.01, lift = actual / expected (2 dp).
RICH_STATS = {
    "total_records": 13,
    "by_dataset": {"311": 8, "DOB": 2, "HPD": 3},
    "by_label": {
        "HEAT/HOT WATER": 5,
        "RODENT": 2,
        "NOISE": 1,
        "HEAT/HOT WATER VIOLATION": 1,
        "MOLD VIOLATION": 1,
        "SELF-CLOSING DOOR VIOLATION": 1,
        "ALTERATION PERMIT": 1,
        "DEMOLITION PERMIT": 1,
    },
    "complaints": 8,
    "permits": 2,
    "violations": 3,
    "windows": {
        "3m": {
            "total": 8,
            "by_dataset": {"311": 4, "DOB": 2, "HPD": 2},
            "complaints": 4,
            "permits": 2,
            "violations": 2,
            "by_label": {
                "HEAT/HOT WATER": 2,
                "RODENT": 1,
                "NOISE": 1,
                "HEAT/HOT WATER VIOLATION": 1,
                "MOLD VIOLATION": 1,
                "ALTERATION PERMIT": 1,
                "DEMOLITION PERMIT": 1,
            },
        },
        "6m": {
            "total": 13,
            "by_dataset": {"311": 8, "DOB": 2, "HPD": 3},
            "complaints": 8,
            "permits": 2,
            "violations": 3,
            "by_label": {
                "HEAT/HOT WATER": 5,
                "RODENT": 2,
                "NOISE": 1,
                "HEAT/HOT WATER VIOLATION": 1,
                "MOLD VIOLATION": 1,
                "SELF-CLOSING DOOR VIOLATION": 1,
                "ALTERATION PERMIT": 1,
                "DEMOLITION PERMIT": 1,
            },
        },
        "12m": {
            "total": 13,
            "by_dataset": {"311": 8, "DOB": 2, "HPD": 3},
            "complaints": 8,
            "permits": 2,
            "violations": 3,
            "by_label": {
                "HEAT/HOT WATER": 5,
                "RODENT": 2,
                "NOISE": 1,
                "HEAT/HOT WATER VIOLATION": 1,
                "MOLD VIOLATION": 1,
                "SELF-CLOSING DOOR VIOLATION": 1,
                "ALTERATION PERMIT": 1,
                "DEMOLITION PERMIT": 1,
            },
        },
        "previous_12m": {"total": 0, "by_dataset": {}, "complaints": 0, "permits": 0, "violations": 0, "by_label": {}},
    },
    "monthly_trend": [
        {"month": "2026-01", "total": 1},
        {"month": "2026-02", "total": 2},
        {"month": "2026-03", "total": 2},
        {"month": "2026-04", "total": 2},
        {"month": "2026-05", "total": 3},
        {"month": "2026-06", "total": 3},
    ],
    "baseline": {
        "borough": "BK",
        "place_units": 1000,
        "borough_units": 100000,
        "by_dataset": {
            "311": {"expected": 12.0, "actual": 8, "lift": 0.67},
            "DOB": {"expected": 2.5, "actual": 2, "lift": 0.8},
            "HPD": {"expected": 4.0, "actual": 3, "lift": 0.75},
        },
        "by_label": {
            "311:HEAT/HOT WATER": {"expected": 2.4, "actual": 5, "lift": 2.08},
            "311:RODENT": {"expected": 2.0, "actual": 2, "lift": 1.0},
            "311:NOISE": {"expected": 4.8, "actual": 1, "lift": 0.21},
            "HPD:HEAT/HOT WATER VIOLATION": {"expected": 0.8, "actual": 1, "lift": 1.25},
            "HPD:MOLD VIOLATION": {"expected": 1.2, "actual": 1, "lift": 0.83},
            "HPD:SELF-CLOSING DOOR VIOLATION": {"expected": 0.6, "actual": 1, "lift": 1.67},
            "DOB:ALTERATION PERMIT": {"expected": 0.8, "actual": 1, "lift": 1.25},
            "DOB:DEMOLITION PERMIT": {"expected": 0.1, "actual": 1, "lift": 10.0},
        },
    },
}


QUIET_STATS = {
    "total_records": 2,
    "by_dataset": {"311": 1, "DOB": 1},
    "by_label": {"NOISE": 1, "ALTERATION PERMIT": 1},
    "complaints": 1,
    "permits": 1,
    "violations": 0,
    "windows": {
        "3m": {
            "total": 2,
            "by_dataset": {"311": 1, "DOB": 1},
            "complaints": 1,
            "permits": 1,
            "violations": 0,
            "by_label": {"NOISE": 1, "ALTERATION PERMIT": 1},
        },
        "6m": {
            "total": 2,
            "by_dataset": {"311": 1, "DOB": 1},
            "complaints": 1,
            "permits": 1,
            "violations": 0,
            "by_label": {"NOISE": 1, "ALTERATION PERMIT": 1},
        },
        "12m": {
            "total": 2,
            "by_dataset": {"311": 1, "DOB": 1},
            "complaints": 1,
            "permits": 1,
            "violations": 0,
            "by_label": {"NOISE": 1, "ALTERATION PERMIT": 1},
        },
        "previous_12m": {"total": 0, "by_dataset": {}, "complaints": 0, "permits": 0, "violations": 0, "by_label": {}},
    },
    "monthly_trend": [
        {"month": "2026-01", "total": 0},
        {"month": "2026-02", "total": 0},
        {"month": "2026-03", "total": 0},
        {"month": "2026-04", "total": 1},
        {"month": "2026-05", "total": 0},
        {"month": "2026-06", "total": 1},
    ],
    "baseline": {
        "borough": "MN",
        "place_units": 1000,
        "borough_units": 100000,
        "by_dataset": {
            "311": {"expected": 80.0, "actual": 1, "lift": 0.01},
            "DOB": {"expected": 15.0, "actual": 1, "lift": 0.07},
            "HPD": {"expected": 40.0, "actual": 0, "lift": 0.0},
        },
        "by_label": {
            "311:NOISE": {"expected": 24.0, "actual": 1, "lift": 0.04},
            "DOB:ALTERATION PERMIT": {"expected": 5.0, "actual": 1, "lift": 0.2},
        },
    },
}


class HandCheckedStatsTests(unittest.TestCase):
    def test_rich_block_stats_match_hand_checked_queries(self):
        brief = generate_brief(rich_place(), RICH_MANIFEST, FakeLlm(compose_response=RICH_COMPOSE))

        self.assertEqual(brief.snapshot_table, RICH_STATS)

    def test_quiet_block_stats_match_hand_checked_queries(self):
        brief = generate_brief(quiet_place(), QUIET_MANIFEST, FakeLlm(compose_response=QUIET_COMPOSE))

        self.assertEqual(brief.snapshot_table, QUIET_STATS)


class SpanningZipTests(unittest.TestCase):
    def test_brief_for_one_side_of_spanning_zip_ignores_the_other_side(self):
        mn07 = PlaceKey(zip_code="10025", community_district="MN07")
        brief = generate_brief(mn07, SPANNING_MANIFEST, FakeLlm(compose_response=SPANNING_COMPOSE))

        self.assertEqual(brief.snapshot_table["total_records"], 2)
        self.assertEqual(brief.snapshot_table["by_label"], {"HEAT/HOT WATER": 1, "ALTERATION PERMIT": 1})
        self.assertEqual(brief.snapshot_table["by_dataset"], {"311": 1, "DOB": 1})

        mn07_ids = {"311-S1", "DOB-S1"}
        for finding in brief.findings:
            for ref in finding.evidence_refs:
                self.assertIn(ref.row_id, mn07_ids)

        dropped = [c for c in brief.caveats if c.startswith("Dropped finding")]
        self.assertTrue(any("Rodent complaints" in c for c in dropped))


class EmptyBlockTests(unittest.TestCase):
    def test_zero_record_block_reports_zeros_not_invented_numbers(self):
        brief = generate_brief(PlaceKey(zip_code="10001", community_district="MN04"), EMPTY_MANIFEST, FakeLlm(compose_response=QUIET_COMPOSE))

        table = brief.snapshot_table
        self.assertEqual(table["total_records"], 0)
        self.assertEqual(table["windows"]["12m"]["total"], 0)
        self.assertEqual(table["windows"]["previous_12m"]["total"], 0)
        self.assertTrue(all(month["total"] == 0 for month in table["monthly_trend"]))
        self.assertEqual(table["baseline"]["by_dataset"]["311"]["lift"], 0.0)
        self.assertEqual(table["baseline"]["by_label"], {})

    def test_zero_record_block_yields_caveats_and_no_confident_findings(self):
        brief = generate_brief(PlaceKey(zip_code="10001", community_district="MN04"), EMPTY_MANIFEST, FakeLlm(compose_response=QUIET_COMPOSE))

        self.assertEqual([f for f in brief.findings if f.confidence in {"Strong", "Moderate"}], [])
        self.assertTrue(brief.caveats)


class EdgeRecordTests(unittest.TestCase):
    """Stats edge behavior, hand-checked against the 4-row edge fixture:
    one row with a missing created_date, one row inside the partial snapshot
    month, and one DOB label with no borough baseline."""

    def test_missing_date_records_count_in_totals_but_never_in_windows(self):
        brief = generate_brief(PlaceKey(zip_code="10001", community_district="MN04"), EDGE_MANIFEST, FakeLlm(compose_response=QUIET_COMPOSE))

        table = brief.snapshot_table
        self.assertEqual(table["total_records"], 4)
        self.assertEqual(table["by_dataset"], {"311": 3, "DOB": 1})
        self.assertEqual(table["by_label"], {"NOISE": 1, "HEAT/HOT WATER": 1, "SIGN PERMIT": 1, "RODENT": 1})
        self.assertEqual(table["windows"]["12m"]["total"], 2)
        self.assertEqual(table["windows"]["12m"]["by_label"], {"NOISE": 1, "SIGN PERMIT": 1})

    def test_partial_snapshot_month_is_excluded_from_windows_and_trend(self):
        # Snapshot is 2026-07-15; the 2026-07-10 row must not leak into the
        # completed-month windows or the trend (Jan-Jun only).
        brief = generate_brief(PlaceKey(zip_code="10001", community_district="MN04"), EDGE_MANIFEST, FakeLlm(compose_response=QUIET_COMPOSE))

        table = brief.snapshot_table
        self.assertEqual(table["windows"]["12m"]["by_dataset"], {"311": 1, "DOB": 1})
        self.assertEqual(
            table["monthly_trend"],
            [
                {"month": "2026-01", "total": 0},
                {"month": "2026-02", "total": 0},
                {"month": "2026-03", "total": 0},
                {"month": "2026-04", "total": 1},
                {"month": "2026-05", "total": 0},
                {"month": "2026-06", "total": 1},
            ],
        )

    def test_label_without_borough_baseline_reports_none_instead_of_guessing(self):
        brief = generate_brief(PlaceKey(zip_code="10001", community_district="MN04"), EDGE_MANIFEST, FakeLlm(compose_response=QUIET_COMPOSE))

        table = brief.snapshot_table
        self.assertEqual(table["baseline"]["by_label"]["DOB:SIGN PERMIT"], {"expected": None, "actual": 1, "lift": None})
        # A label whose only records have missing dates is visible in totals
        # but absent from the window-based baseline comparison.
        self.assertNotIn("311:HEAT/HOT WATER", table["baseline"]["by_label"])


class MissingBaselineManifestTests(unittest.TestCase):
    def test_manifest_without_borough_baselines_is_refused(self):
        with self.assertRaises(ValueError):
            generate_brief(PlaceKey(zip_code="10001", community_district="MN04"), NO_BASELINE_MANIFEST, FakeLlm(compose_response=QUIET_COMPOSE))


class ComposerContextTests(unittest.TestCase):
    def test_composer_receives_only_place_key_stats_and_retrieved_evidence(self):
        llm = FakeLlm(compose_response=RICH_COMPOSE)
        generate_brief(rich_place(), RICH_MANIFEST, llm)

        context = llm.last_context
        self.assertEqual(set(context), {"place", "snapshot", "stats", "evidence"})
        self.assertEqual(context["place"], {"zip_code": "11217", "community_district": "BK06"})
        self.assertEqual(context["stats"], RICH_STATS)
        self.assertLessEqual(len(context["evidence"]), 20)
        self.assertTrue(
            all(r["zip_code"] == "11217" and r["community_district"] == "BK06" for r in context["evidence"])
        )

    def test_invalid_composer_response_yields_caveated_brief_not_partial_findings(self):
        malformed = {"summary": "x", "findings": [{"claim": "no evidence refs"}], "caveats": []}
        brief = generate_brief(rich_place(), RICH_MANIFEST, FakeLlm(compose_response=malformed))

        self.assertEqual(brief.findings, [])
        self.assertEqual(brief.summary, "")
        self.assertEqual(brief.snapshot_table, RICH_STATS)
        self.assertTrue(any("composer" in caveat.lower() for caveat in brief.caveats))

    def test_snapshot_refs_resolve_into_sources(self):
        brief = generate_brief(rich_place(), RICH_MANIFEST, FakeLlm(compose_response=RICH_COMPOSE))

        source_ids = {(ref.dataset, ref.row_id) for ref in brief.sources}
        self.assertIn(("311", "311-1"), source_ids)
        self.assertIn(("DOB", "DOB-2"), source_ids)
