"""Ranking rubric seam (PRD section 12): multi-factor finding ranking.

The rubric is computed deterministically in code — never by the LLM — from
recency (12m vs previous 12m), relative lift vs the borough baseline,
source-stream diversity, severity class, and citation strength. The composer
is prompted with label_rank scores; the pipeline re-ranks composed findings
so the rendered report order is deterministic and testable.
"""

from __future__ import annotations

import unittest

from blockbrief.brief import EvidenceRef, Finding
from blockbrief.rank import label_rank_scores, rank_findings
from tests.support import RICH_STATS, load_records


def _finding(claim: str, refs: list[EvidenceRef], confidence: str = "Moderate") -> Finding:
    return Finding(claim=claim, evidence_refs=refs, confidence=confidence)


def _ref(dataset: str, row_id: str, snippet: str, date: str) -> EvidenceRef:
    return EvidenceRef(
        dataset=dataset,
        row_id=row_id,
        url=f"https://example.test/{dataset}/{row_id}",
        snippet=snippet,
        date=date,
    )


class RankFindingsTests(unittest.TestCase):
    def setUp(self):
        self.records = load_records("fixtures/rich_block.jsonl")
        self.heat = _finding(
            "Heat complaints recurred with matching violations.",
            [
                _ref("311", "311-1", "Heat and hot water not working in apartment building", "2026-06-01"),
                _ref("HPD", "HPD-1", "Heat and hot water violation issued after inspection", "2026-05-02"),
            ],
            confidence="Strong",
        )
        self.demolition = _finding(
            "A demolition permit was issued.",
            [_ref("DOB", "DOB-2", "Demolition permit for vacant building", "2026-06-12")],
        )
        self.rodent = _finding(
            "Rodent complaints were reported twice.",
            [_ref("311", "311-6", "Rat sightings in the rear yard and basement", "2026-05-20")],
        )

    def test_multi_stream_high_lift_finding_ranks_first(self):
        ordered = rank_findings([self.demolition, self.rodent, self.heat], RICH_STATS, self.records)

        self.assertEqual([f.claim for f in ordered], [self.heat.claim, self.demolition.claim, self.rodent.claim])

    def test_top_k_caps_the_returned_findings(self):
        ordered = rank_findings([self.heat, self.demolition, self.rodent], RICH_STATS, self.records, k=2)

        self.assertEqual(len(ordered), 2)
        self.assertEqual(ordered[0], self.heat)

    def test_tiebreak_keeps_original_order(self):
        a = _finding("A", [_ref("DOB", "DOB-2", "Demolition permit for vacant building", "2026-06-12")])
        b = _finding("B", [_ref("DOB", "DOB-2", "Demolition permit for vacant building", "2026-06-12")])

        ordered = rank_findings([a, b], RICH_STATS, self.records)

        self.assertEqual(ordered[0], a)
        self.assertEqual(ordered[1], b)

    def test_finding_with_unknown_label_gets_neutral_score_not_crash(self):
        mystery = _finding("Mystery", [_ref("311", "311-1", "Heat and hot water not working in apartment building", "2026-06-01")])

        score = rank_findings([mystery], RICH_STATS, self.records)[0]

        self.assertEqual(score, mystery)


class LabelRankScoresTests(unittest.TestCase):
    def test_high_lift_severe_label_outranks_low_lift_noise(self):
        scores = label_rank_scores(RICH_STATS)

        self.assertGreater(scores["311:HEAT/HOT WATER"], scores["311:NOISE"])
        self.assertGreater(scores["311:HEAT/HOT WATER"], scores["311:RODENT"])

    def test_every_scored_label_is_keyed_dataset_colon_label(self):
        scores = label_rank_scores(RICH_STATS)

        self.assertTrue(all(":" in key for key in scores))
        self.assertIn("DOB:DEMOLITION PERMIT", scores)
