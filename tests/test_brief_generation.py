"""Primary seam: generate_brief(place_key, snapshot_manifest) -> Brief.

These tests read like specifications: "given a rich block fixture, the brief
contains only findings whose citations resolve" and "given a quiet block, the
brief contains caveats and no confident findings."
"""

import unittest
import pathlib
import tempfile

from blockbrief.brief import PlaceKey
from blockbrief import corpus
from blockbrief.pipeline import generate_brief
from tests.support import (
    QUIET_COMPOSE,
    QUIET_STATS,
    RICH_COMPOSE,
    RICH_STATS,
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

    def test_snapshot_context_carries_label_rank_for_composer_ordering(self):
        llm = FakeLlm(compose_response=RICH_COMPOSE)
        generate_brief(rich_place(), RICH_MANIFEST, llm)

        label_rank = llm.last_context["snapshot"]["label_rank"]
        self.assertIn("311:HEAT/HOT WATER", label_rank)
        self.assertGreater(label_rank["311:HEAT/HOT WATER"], label_rank["311:NOISE"])


class CorpusBackedBriefTests(unittest.TestCase):
    def test_corpus_backed_retrieval_yields_the_same_verifiable_brief(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = str(pathlib.Path(tmp.name) / "corpus.db")
        corpus.build_corpus(db, load_records(RICH_RECORDS))

        brief = generate_brief(
            rich_place(),
            RICH_MANIFEST,
            FakeLlm(compose_response=RICH_COMPOSE),
            corpus_path=db,
        )

        self.assertGreaterEqual(len(brief.findings), 3)
        self.assertTrue(_citations_resolve(brief, RICH_RECORDS))


class WindowScopedEvidenceTests(unittest.TestCase):
    def test_evidence_excludes_partial_month_and_undated_rows_before_top_k(self):
        llm = FakeLlm(compose_response=QUIET_COMPOSE)
        generate_brief(PlaceKey(zip_code="10001", community_district="MN04"), EDGE_MANIFEST, llm)

        evidence = llm.last_context["evidence"]
        self.assertTrue(evidence)
        self.assertTrue(all(r["created_date"] < "2026-07-01" for r in evidence))
        self.assertNotIn("311-E3", {r["row_id"] for r in evidence})  # partial-month row
        self.assertNotIn("311-E2", {r["row_id"] for r in evidence})  # undated row


class ComposerRetryTests(unittest.TestCase):
    def test_data_rich_block_retries_empty_composer_output_once(self):
        class FlakyLlm(FakeLlm):
            def compose_brief(self, context):
                self.compose_calls += 1
                if self.compose_calls == 1:
                    return {"summary": "s", "snapshot_refs": [], "findings": [], "caveats": []}
                return self.compose_response

        llm = FlakyLlm(compose_response=RICH_COMPOSE)

        brief = generate_brief(rich_place(), RICH_MANIFEST, llm)

        self.assertEqual(llm.compose_calls, 2)
        self.assertGreaterEqual(len(brief.findings), 3)

    def test_thin_block_is_not_retried(self):
        class EmptyLlm(FakeLlm):
            def compose_brief(self, context):
                self.compose_calls += 1
                return {"summary": "s", "snapshot_refs": [], "findings": [], "caveats": ["thin"]}

        llm = EmptyLlm()

        brief = generate_brief(quiet_place(), QUIET_MANIFEST, llm)

        self.assertEqual(llm.compose_calls, 1)
        self.assertEqual(brief.findings, [])
