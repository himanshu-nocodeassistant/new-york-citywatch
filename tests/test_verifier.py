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
