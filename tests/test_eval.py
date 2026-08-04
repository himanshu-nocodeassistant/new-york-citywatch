"""Eval harness seam (PRD section 14): metric functions, regression gate, golden run.

The harness is its own seam: metrics are computed from golden-block specs,
briefs, and records; the regression gate blocks on the PRD thresholds; and
`run_eval` stores every run in results/ so drift is visible over time. The
offline run below is deterministic (pinned composer responses + a judge double
that always supports) so the gate can be exercised in CI.
"""

from __future__ import annotations

import json
import pathlib
import tempfile
import unittest

from blockbrief import eval as evalmod
from blockbrief.brief import EvidenceRef, Finding
from tests.support import RICH_COMPOSE, FakeLlm, load_records


def _ref(dataset: str, row_id: str, snippet: str) -> EvidenceRef:
    return EvidenceRef(
        dataset=dataset,
        row_id=row_id,
        url=f"https://example.test/{dataset}/{row_id}",
        snippet=snippet,
    )


def _finding(claim: str, refs: list[EvidenceRef], confidence: str = "Moderate") -> Finding:
    return Finding(claim=claim, evidence_refs=refs, confidence=confidence)


class CitationValidityTests(unittest.TestCase):
    def setUp(self):
        self.records = load_records("fixtures/rich_block.jsonl")

    def test_all_resolving_findings_give_full_validity(self):
        findings = [
            _finding("Heat issue.", [_ref("311", "311-1", "Heat and hot water not working in apartment building")]),
            _finding("Permit.", [_ref("DOB", "DOB-2", "Demolition permit for vacant building")]),
        ]

        result = evalmod.citation_validity(findings, self.records)

        self.assertEqual(result, {"valid": 2, "total": 2, "rate": 1.0})

    def test_unresolvable_ref_counts_invalid_and_is_listed_as_fabricated(self):
        findings = [_finding("Made up.", [_ref("311", "NOPE", "this row does not exist")])]

        result = evalmod.citation_validity(findings, self.records)

        self.assertEqual(result["valid"], 0)
        self.assertEqual(result["rate"], 0.0)
        fabricated = [ref for finding in findings for ref in finding.evidence_refs if not evalmod._resolves(ref, self.records)]
        self.assertEqual(len(fabricated), 1)


class ClaimSupportTests(unittest.TestCase):
    def test_precision_from_recorded_verdicts(self):
        pre = evalmod.claim_support(["supported", "supported", "near_miss"])
        post = evalmod.claim_support(["supported", "supported"])

        self.assertEqual(pre["rate"], 2 / 3)
        self.assertEqual(post["rate"], 1.0)


class GoldenGuardrailTests(unittest.TestCase):
    def setUp(self):
        self.golden = evalmod.load_golden_set()
        self.rich_block = next(b for b in self.golden if b["id"] == "rich-park-slope")

    def test_golden_set_has_eight_blocks_across_all_categories(self):
        categories = {b["category"] for b in self.golden}

        self.assertEqual(len(self.golden), 8)
        self.assertEqual(categories, {"documented", "quiet", "ambiguous"})

    def test_coverage_guardrail_passes_rich_block(self):
        records = load_records("fixtures/rich_block.jsonl")
        llm = FakeLlm(compose_response=RICH_COMPOSE)
        result = evalmod.evaluate_block(self.rich_block, llm, judge=lambda finding: "supported")

        self.assertTrue(result["coverage"]["passed"])
        self.assertGreaterEqual(result["coverage"]["actual"], 3)
        self.assertEqual(result["citation_validity"]["rate"], 1.0)
        self.assertEqual(result["fabricated_citations"], [])
        self.assertEqual(result["negative_cases"], [])
        self.assertEqual(result["expected_findings_missing"], [])

    def test_quiet_block_hedges(self):
        quiet_block = next(b for b in self.golden if b["id"] == "quiet-chelsea")
        llm = FakeLlm(compose_response=json.loads(pathlib.Path("eval/responses/quiet_chelsea.json").read_text()))

        result = evalmod.evaluate_block(quiet_block, llm, judge=lambda finding: "supported")

        self.assertTrue(result["hedge"])
        self.assertEqual(result["findings"], [])

    def test_ambiguous_block_never_claims_strong(self):
        ambiguous_block = next(b for b in self.golden if b["id"] == "ambiguous-noise")
        response = json.loads(pathlib.Path("eval/responses/ambiguous_noise.json").read_text())

        result = evalmod.evaluate_block(ambiguous_block, FakeLlm(compose_response=response), judge=lambda finding: "supported")

        self.assertTrue(result["hedge"])
        self.assertTrue(all(f["confidence"] != "Strong" for f in result["findings"]))


class RegressionGateTests(unittest.TestCase):
    def test_gate_blocks_on_fabricated_citation(self):
        aggregate = {
            "citation_validity": {"rate": 1.0},
            "claim_support_post": {"rate": 1.0},
            "fabricated_citations": 1,
            "coverage": {"passed": 1, "required": 1},
            "negative_case_violations": 0,
            "dataset_violations": 0,
            "expected_findings_missing": 0,
        }

        with self.assertRaises(evalmod.EvalGateError):
            evalmod.regression_gate(aggregate)

    def test_gate_blocks_on_low_citation_validity_and_coverage(self):
        aggregate = {
            "citation_validity": {"rate": 0.8},
            "claim_support_post": {"rate": 0.95},
            "fabricated_citations": 0,
            "coverage": {"passed": 1, "required": 4},
            "negative_case_violations": 0,
            "dataset_violations": 0,
            "expected_findings_missing": 0,
        }

        with self.assertRaises(evalmod.EvalGateError) as ctx:
            evalmod.regression_gate(aggregate)
        self.assertIn("citation validity", str(ctx.exception))
        self.assertIn("coverage", str(ctx.exception))

    def test_gate_passes_healthy_run(self):
        aggregate = {
            "citation_validity": {"rate": 1.0},
            "claim_support_post": {"rate": 1.0},
            "fabricated_citations": 0,
            "coverage": {"passed": 4, "required": 4},
            "negative_case_violations": 0,
            "dataset_violations": 0,
            "expected_findings_missing": 0,
        }

        evalmod.regression_gate(aggregate)  # no exception


class RunEvalTests(unittest.TestCase):
    def test_run_eval_end_to_end_writes_results_and_passes_gate(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        llm = FakeLlm(compose_response=RICH_COMPOSE)
        golden = [b for b in evalmod.load_golden_set() if b["id"] == "rich-park-slope"]

        report = evalmod.run_eval(llm, golden_set=golden, results_dir=tmp.name, judge=lambda finding: "supported")

        self.assertEqual(report["aggregate"]["citation_validity"]["rate"], 1.0)
        self.assertTrue(pathlib.Path(report["paths"]["report"]).exists())
        self.assertTrue(pathlib.Path(report["paths"]["findings"]).exists())
        evalmod.regression_gate(report["aggregate"])

    def test_run_eval_records_live_usage_metrics_when_available(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        class UsageLlm(FakeLlm):
            def usage_summary(self):
                return {"seconds": 2.5, "composer_calls": 1, "judge_calls": 8}

            def cost_estimate(self):
                return 0.001

        golden = [b for b in evalmod.load_golden_set() if b["id"] == "rich-park-slope"]
        report = evalmod.run_eval(UsageLlm(compose_response=RICH_COMPOSE), golden_set=golden, results_dir=tmp.name, judge=lambda finding: "supported")

        self.assertEqual(report["aggregate"]["latency_seconds"], 2.5)
        self.assertEqual(report["aggregate"]["cost_usd"], 0.001)
        self.assertEqual(report["meta"]["mode"], "live")
