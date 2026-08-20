"""Risk-critical seam: verify(finding) -> Verdict.

The verifier is the truthfulness gate: it resolves citations in code and
checks claim-support through the judge boundary.
"""

import unittest

from blockbrief.brief import EvidenceRef, Finding
from blockbrief.verifier import verify
from tests.support import FakeLlm, load_records

RICH_RECORDS = "fixtures/rich_block.jsonl"


def _ref(snippet="Heat and hot water not working in apartment building", row_id="311-1", dataset="311"):
    return EvidenceRef(
        dataset=dataset,
        row_id=row_id,
        url=f"https://data.cityofnewyork.us/d/erm2-nwe9/1/{row_id}",
        snippet=snippet,
        date="2026-06-01",
    )


def _finding(claim="Heat and hot water not working", confidence="Moderate", refs=None):
    return Finding(
        claim=claim,
        evidence_refs=refs if refs is not None else [_ref()],
        confidence=confidence,
        timeframe=None,
    )


class VerifierTests(unittest.TestCase):
    def setUp(self):
        self.records = load_records(RICH_RECORDS)

    def test_supported_claim_passes(self):
        verdict = verify(_finding(), self.records, FakeLlm(judge_status="supported"))
        self.assertEqual(verdict.status, "supported")

    def test_contradicted_claim_rejected(self):
        verdict = verify(_finding(), self.records, FakeLlm(judge_status="contradicted"))
        self.assertEqual(verdict.status, "contradicted")

    def test_absent_claim_rejected(self):
        verdict = verify(_finding(), self.records, FakeLlm(judge_status="absent"))
        self.assertEqual(verdict.status, "absent")

    def test_near_miss_downgraded(self):
        verdict = verify(_finding(), self.records, FakeLlm(judge_status="near_miss"))
        self.assertEqual(verdict.status, "near_miss")

    def test_fabricated_snippet_rejected(self):
        verdict = verify(_finding(refs=[_ref(snippet="This snippet appears in no record")]), self.records, FakeLlm())
        self.assertEqual(verdict.status, "ref_unresolved")

    def test_missing_row_rejected(self):
        verdict = verify(_finding(refs=[_ref(row_id="no-such-row")]), self.records, FakeLlm())
        self.assertEqual(verdict.status, "ref_unresolved")

    def test_speculative_confidence_rejected(self):
        verdict = verify(_finding(confidence="Speculative"), self.records, FakeLlm())
        self.assertEqual(verdict.status, "rejected")

    def test_strong_requires_two_independent_evidence_streams(self):
        verdict = verify(_finding(confidence="Strong"), self.records, FakeLlm())
        self.assertEqual(verdict.status, "rejected")

    def test_strong_with_two_datasets_passes(self):
        refs = [
            _ref(dataset="311"),
            _ref(dataset="HPD", row_id="HPD-1", snippet="Heat and hot water violation issued after inspection"),
        ]
        verdict = verify(_finding(confidence="Strong", refs=refs), self.records, FakeLlm())
        self.assertEqual(verdict.status, "supported")

    def test_judge_failure_falls_back_to_quote_overlap(self):
        finding = _finding(claim="Heat and hot water not working in apartment building")
        verdict = verify(finding, self.records, FakeLlm(judge_status=None))
        self.assertEqual(verdict.status, "supported")


class DeterministicNumberCheckTests(unittest.TestCase):
    def setUp(self):
        self.records = load_records(RICH_RECORDS)
        self.stats = {
            "windows": {"12m": {"total": 100, "by_label": {"CLASS B VIOLATION": 7741, "HEAT/HOT WATER": 5506}}},
            "baseline": {"by_label": {}},
        }

    def test_wrong_claim_number_rejected_before_judge(self):
        llm = FakeLlm(judge_status="supported")
        finding = _finding(claim="There were 8,449 Class B violations in the past year.")

        verdict = verify(finding, self.records, llm, stats=self.stats)

        self.assertEqual(verdict.status, "near_miss")
        self.assertEqual(llm.judge_calls, 0)  # deterministic check short-circuits the judge

    def test_exact_claim_number_passes_to_judge(self):
        llm = FakeLlm(judge_status="supported")
        finding = _finding(claim="There were 5,506 heat complaints in the past year.")

        verdict = verify(finding, self.records, llm, stats=self.stats)

        self.assertEqual(verdict.status, "supported")
        self.assertEqual(llm.judge_calls, 1)

    def test_small_phrase_numbers_are_not_checked(self):
        llm = FakeLlm(judge_status="supported")
        finding = _finding(claim="Complaints recurred over 12 months.")

        verdict = verify(finding, self.records, llm, stats=self.stats)

        self.assertEqual(verdict.status, "supported")
        self.assertEqual(llm.judge_calls, 1)

    def test_zip_codes_in_claims_are_not_checked_as_counts(self):
        llm = FakeLlm(judge_status="supported")
        finding = _finding(claim="A heat complaint was reported on the Upper West Side side of ZIP 10025 in May 2026.")

        verdict = verify(finding, self.records, llm, stats=self.stats)

        self.assertEqual(verdict.status, "supported")
        self.assertEqual(llm.judge_calls, 1)

    def test_311_service_name_in_claims_is_not_checked_as_a_count(self):
        llm = FakeLlm(judge_status="supported")
        finding = _finding(
            claim="HEAT/HOT WATER accounted for 5,506 records in the past 12 months, the most common 311 complaint type."
        )

        verdict = verify(finding, self.records, llm, stats=self.stats)

        self.assertEqual(verdict.status, "supported")
        self.assertEqual(llm.judge_calls, 1)

    def test_without_stats_number_check_is_skipped(self):
        llm = FakeLlm(judge_status="supported")
        finding = _finding(claim="There were 8,449 Class B violations in the past year.")

        verdict = verify(finding, self.records, llm, stats=None)

        self.assertEqual(verdict.status, "supported")
        self.assertEqual(llm.judge_calls, 1)

    def test_snippet_matching_label_resolves_generic_description_rows(self):
        record = {
            "dataset": "311",
            "row_id": "69544566",
            "url": "u",
            "zip_code": "10023",
            "community_district": "MN07",
            "record_type": "complaint",
            "label": "Noise - Helicopter",
            "description": "Other",
            "created_date": "2026-06-30",
        }
        finding = _finding(refs=[_ref(snippet="Noise - Helicopter", row_id="69544566")])

        verdict = verify(finding, [record], FakeLlm(judge_status="supported"))

        self.assertEqual(verdict.status, "supported")
