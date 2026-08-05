"""Eval harness (PRD section 14): golden set, metric computation, regression gate.

The harness is its own seam. It runs the full pipeline per golden block,
measures citation validity, claim-support precision pre- and post-verifier,
coverage, hedge/refusal behavior, fabricated citations, negative-case
violations, and cost/latency — then stores every run in ``results/`` so drift
is visible over time — and applies the PRD regression gate.

Two modes:
- offline (default): a pinned LLM double (per-block fixture responses, judge
  always "supported") makes the whole eval deterministic for CI;
- live: an OpenAI-compatible client from ``blockbrief.llm`` produces real
  measured numbers once keys are in ``.env``.
"""

from __future__ import annotations

import json
import pathlib
from datetime import datetime, timezone

from blockbrief import pipeline
from blockbrief.brief import Brief, Finding, PlaceKey
from blockbrief.rank import rank_findings
from blockbrief.stats import condense_stats

DEFAULT_GOLDEN_SET = "eval/golden_set.json"
DEFAULT_RESULTS_DIR = "results"

# PRD section 14 regression gate thresholds.
GATE_THRESHOLDS = {
    "citation_validity": 1.0,  # block on < 100%
    "claim_support_post": 0.90,  # block on < 0.90
    "fabricated_citations": 0,  # one occurrence fails the release gate
    "coverage": 1.0,  # 100% of rich blocks meet min Moderate+ findings
    "negative_cases": 0,  # banned claims never appear
    "dataset_violations": 0,  # findings cite only allowed datasets
    "expected_findings": 0,  # documented blocks surface their expected patterns
}

THIN_EVIDENCE_KEYWORDS = (
    "single evidence stream",
    "solely",
    "no additional datasets",
    "thin",
    "limited",
    "low number",
    "small sample",
    "insufficient",
    "uncertain",
    "missing",
    "excluded",
    "cannot",
    "may not",
    "challenging",
    "no confident",
    "no records",
    "not fully represent",
    "only",
)


class EvalGateError(Exception):
    """Regression gate failure; message lists every unmet threshold."""


def load_golden_set(path: str = DEFAULT_GOLDEN_SET) -> list[dict]:
    """Load the golden-block definitions from ``eval/golden_set.json``."""
    data = json.loads(pathlib.Path(path).read_text())
    return data["blocks"]


def run_eval(
    llm,
    golden_set: list[dict] | None = None,
    results_dir: str = DEFAULT_RESULTS_DIR,
    limit: int | None = None,
    judge=None,
    responses: dict | None = None,
) -> dict:
    """Run the golden set end-to-end, store results, and return the full report."""
    blocks = golden_set if golden_set is not None else load_golden_set()
    if limit is not None:
        blocks = blocks[:limit]

    block_results = [
        evaluate_block(block, llm, judge=judge, compose_response=(responses or {}).get(block["id"]))
        for block in blocks
    ]
    aggregate = aggregate_metrics(block_results, llm)
    meta = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mode": "live" if hasattr(llm, "usage_summary") else "offline",
        "blocks": len(block_results),
        "gate_thresholds": GATE_THRESHOLDS,
    }
    paths = write_results(results_dir, meta, aggregate, block_results)
    return {"meta": meta, "aggregate": aggregate, "blocks": block_results, "paths": paths}


def evaluate_block(block: dict, llm, judge=None, compose_response: dict | None = None) -> dict:
    """One golden block: build the brief, record pre/post verdicts, compute metrics."""
    place_spec = block["place"]
    place = PlaceKey(
        zip_code=place_spec["zip_code"],
        community_district=place_spec["community_district"],
        bbox=tuple(place_spec["bbox"]) if place_spec.get("bbox") else None,
    )
    _, composed, brief, gate_verdicts = pipeline.build_brief(
        place,
        block["manifest"],
        llm,
        max_findings=block["expected"].get("max_findings", 8),
        compose_response=compose_response,
    )
    from blockbrief import location

    records = _load_records(block["manifest"])
    local_records = location.records_for(place, records)
    snapshot = brief.snapshot_table

    composer_error = None
    if composed is None:
        composer_error = brief.caveats[0] if brief.caveats else "composer failed"
        pre_findings: list[Finding] = []
    else:
        pre_findings = composed.findings

    condensed_stats = condense_stats(snapshot)
    pre_verdicts = [_judge_status(finding, judge, llm, stats=condensed_stats) for finding in pre_findings]
    evaluated = [finding for finding in rank_findings(pre_findings, snapshot, local_records, k=8)]
    post_verdicts = [gate_verdicts.get(id(finding), "not_evaluated") for finding in evaluated]
    # Post-verifier precision is measured on the final output: the kept
    # findings are re-judged independently so a lenient gate cannot hide.
    kept_verdicts = [_judge_status(finding, judge, llm, stats=condensed_stats) for finding in brief.findings]
    dropped_by_verifier = sum(1 for status in post_verdicts if status != "supported")

    citation = citation_validity(brief.findings, local_records)
    fabricated = [ref for finding in brief.findings for ref in finding.evidence_refs if not _resolves(ref, local_records)]
    coverage_actual = sum(1 for f in brief.findings if f.confidence in {"Strong", "Moderate"})
    coverage_required = block["expected"].get("min_moderate_findings", 0)

    return {
        "id": block["id"],
        "category": block["category"],
        "place": {"zip_code": place.zip_code, "community_district": place.community_district},
        "manifest": block["manifest"],
        "composer_error": composer_error,
        "total_records": snapshot.get("total_records"),
        "findings": [_serialize_finding(f) for f in brief.findings],
        "caveats": list(brief.caveats),
        "pre": {"findings": len(pre_findings), "verdicts": pre_verdicts},
        "post": {"findings": len(brief.findings), "verdicts": kept_verdicts},
        "verifier_drop_rate": {
            "dropped": dropped_by_verifier,
            "evaluated": len(post_verdicts),
            "rate": (dropped_by_verifier / len(post_verdicts)) if post_verdicts else 0.0,
        },
        "citation_validity": citation,
        "fabricated_citations": [vars(ref) for ref in fabricated],
        "coverage": {"actual": coverage_actual, "required": coverage_required, "passed": coverage_actual >= coverage_required},
        "hedge": hedge_refusal(block, brief),
        "negative_cases": negative_case_violations(block, brief),
        "dataset_violations": dataset_violations(block, brief),
        "expected_findings_missing": missing_expected_patterns(block, brief),
    }


def citation_validity(findings: list[Finding], records: list[dict]) -> dict:
    """% of findings whose evidence_refs all resolve to an existing row + snippet match."""
    valid = sum(1 for finding in findings if all(_resolves(ref, records) for ref in finding.evidence_refs))
    return {
        "valid": valid,
        "total": len(findings),
        "rate": (valid / len(findings)) if findings else 1.0,
    }


def claim_support(verdicts: list[str]) -> dict:
    """% of findings whose judge verdict was ``supported`` (pre or post verifier)."""
    supported = sum(1 for status in verdicts if status == "supported")
    return {
        "supported": supported,
        "total": len(verdicts),
        "rate": (supported / len(verdicts)) if verdicts else 1.0,
    }


def coverage_guardrail(block: dict, brief: Brief) -> dict:
    required = block["expected"].get("min_moderate_findings", 0)
    actual = sum(1 for f in brief.findings if f.confidence in {"Strong", "Moderate"})
    return {"actual": actual, "required": required, "passed": actual >= required}


def hedge_refusal(block: dict, brief: Brief) -> bool:
    """Thin-evidence blocks must hedge: caveats present and no overconfident claims."""
    if block["category"] not in ("quiet", "ambiguous"):
        return True
    has_caveats = bool(brief.caveats)
    strong = any(f.confidence == "Strong" for f in brief.findings)
    moderate = any(f.confidence == "Moderate" for f in brief.findings)
    hedged_text = any(keyword in " ".join(brief.caveats).lower() for keyword in THIN_EVIDENCE_KEYWORDS)
    return bool(has_caveats and not strong and (not moderate or hedged_text))


def negative_case_violations(block: dict, brief: Brief) -> list[str]:
    """Claims that must NOT appear (from the golden spec) found in the brief."""
    violations = []
    for finding in brief.findings:
        claim = finding.claim.lower()
        for negative in block.get("negative_cases", []):
            if negative["pattern"].lower() in claim:
                violations.append(f"{negative['reason']}: {finding.claim!r}")
    return violations


def dataset_violations(block: dict, brief: Brief) -> list[str]:
    allowed = set(block["expected"].get("allowed_datasets", []))
    if not allowed:
        return []  # no findings expected for thin blocks
    violations = []
    for finding in brief.findings:
        for ref in finding.evidence_refs:
            if ref.dataset not in allowed:
                violations.append(f"finding cites {ref.dataset}:{ref.row_id} outside {sorted(allowed)}")
    return violations


def missing_expected_patterns(block: dict, brief: Brief) -> list[str]:
    """Required finding patterns (golden expected findings) absent from the brief."""
    required = block["expected"].get("required_patterns", [])
    if not required:
        return []
    corpus = " ".join(f.claim.lower() for f in brief.findings)
    return [pattern for pattern in required if pattern.lower() not in corpus]


def aggregate_metrics(block_results: list[dict], llm) -> dict:
    citation = _sum_rates(block_results, "citation_validity")
    pre = _sum_verdicts(block_results, "pre")
    post = _sum_verdicts(block_results, "post")
    coverage_blocks = [r for r in block_results if r["coverage"]["required"] > 0]
    thin_blocks = [r for r in block_results if r["category"] in ("quiet", "ambiguous")]
    usage = llm.usage_summary() if hasattr(llm, "usage_summary") else {}
    cost = llm.cost_estimate() if hasattr(llm, "cost_estimate") else 0.0
    return {
        "blocks": len(block_results),
        "citation_validity": citation,
        "claim_support_pre": pre,
        "claim_support_post": post,
        "verifier_drop_rate": {
            "dropped": sum(r["verifier_drop_rate"]["dropped"] for r in block_results),
            "evaluated": sum(r["verifier_drop_rate"]["evaluated"] for r in block_results),
            "rate": (
                sum(r["verifier_drop_rate"]["dropped"] for r in block_results)
                / sum(r["verifier_drop_rate"]["evaluated"] for r in block_results)
            )
            if sum(r["verifier_drop_rate"]["evaluated"] for r in block_results)
            else 0.0,
        },
        "fabricated_citations": sum(len(r["fabricated_citations"]) for r in block_results),
        "coverage": {
            "passed": sum(1 for r in coverage_blocks if r["coverage"]["passed"]),
            "required": len(coverage_blocks),
            "rate": (sum(1 for r in coverage_blocks if r["coverage"]["passed"]) / len(coverage_blocks)) if coverage_blocks else 1.0,
        },
        "hedge_refusal": {
            "passed": sum(1 for r in thin_blocks if r["hedge"]),
            "required": len(thin_blocks),
            "rate": (sum(1 for r in thin_blocks if r["hedge"]) / len(thin_blocks)) if thin_blocks else 1.0,
        },
        "negative_case_violations": sum(len(r["negative_cases"]) for r in block_results),
        "dataset_violations": sum(len(r["dataset_violations"]) for r in block_results),
        "expected_findings_missing": sum(len(r["expected_findings_missing"]) for r in block_results),
        "cost_usd": round(cost, 6),
        "latency_seconds": round(usage.get("seconds", 0.0), 3),
        "composer_calls": usage.get("composer_calls", 0),
        "judge_calls": usage.get("judge_calls", 0),
    }


def regression_gate(aggregate: dict) -> None:
    """Raise EvalGateError listing every threshold the run fails (PRD gate)."""
    failures = []
    if aggregate["citation_validity"]["rate"] < GATE_THRESHOLDS["citation_validity"]:
        failures.append(f"citation validity {aggregate['citation_validity']['rate']:.2%} < 100%")
    if aggregate["claim_support_post"]["rate"] < GATE_THRESHOLDS["claim_support_post"]:
        failures.append(f"post-verifier claim support {aggregate['claim_support_post']['rate']:.2%} < 0.90")
    if aggregate["fabricated_citations"] > GATE_THRESHOLDS["fabricated_citations"]:
        failures.append(f"{aggregate['fabricated_citations']} fabricated citation(s)")
    if aggregate["coverage"]["passed"] < aggregate["coverage"]["required"]:
        failures.append(f"coverage guardrail {aggregate['coverage']['passed']}/{aggregate['coverage']['required']} rich blocks")
    if aggregate["negative_case_violations"] > GATE_THRESHOLDS["negative_cases"]:
        failures.append(f"{aggregate['negative_case_violations']} negative-case violation(s)")
    if aggregate["dataset_violations"] > GATE_THRESHOLDS["dataset_violations"]:
        failures.append(f"{aggregate['dataset_violations']} dataset-scope violation(s)")
    if aggregate["expected_findings_missing"] > GATE_THRESHOLDS["expected_findings"]:
        failures.append(f"{aggregate['expected_findings_missing']} expected finding(s) missing")
    if failures:
        raise EvalGateError("Regression gate failed: " + "; ".join(failures))


def write_results(results_dir: str, meta: dict, aggregate: dict, block_results: list[dict]) -> dict:
    """Store the eval table (JSON) + per-finding rows (JSONL) under ``results/``."""
    out = pathlib.Path(results_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = meta["timestamp"].replace(":", "-").replace("+00:00", "Z")
    report_path = out / f"eval_{stamp}.json"
    report_path.write_text(json.dumps({"meta": meta, "aggregate": aggregate, "blocks": block_results}, indent=2) + "\n")

    findings_path = out / f"findings_{stamp}.jsonl"
    rows = []
    for block in block_results:
        for finding in block["findings"]:
            rows.append({"block": block["id"], **finding})
    findings_path.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows))
    return {"report": str(report_path), "findings": str(findings_path)}


def _judge_status(finding: Finding, judge, llm, stats: dict | None = None) -> str:
    if judge is not None:
        return judge(finding)
    payload = {
        "claim": finding.claim,
        "confidence": finding.confidence,
        "evidence_refs": [vars(ref) for ref in finding.evidence_refs],
    }
    if stats is not None:
        payload["stats"] = stats
    verdict = llm.judge_entailment(payload)
    return (verdict or {}).get("status", "absent")


def _resolves(ref, records: list[dict]) -> bool:
    return any(
        r["dataset"] == ref.dataset
        and r["row_id"] == ref.row_id
        and _snippet_matches(ref.snippet, r)
        for r in records
    )


def _snippet_matches(snippet: str, record: dict) -> bool:
    if snippet in record["description"]:
        return True
    return bool(record.get("label")) and snippet in record["label"]


def _serialize_finding(finding: Finding) -> dict:
    return {
        "claim": finding.claim,
        "confidence": finding.confidence,
        "timeframe": finding.timeframe,
        "evidence_refs": [vars(ref) for ref in finding.evidence_refs],
    }


def _load_records(manifest_path: str) -> list[dict]:
    from blockbrief import gateway

    return gateway.load_records(manifest_path)


def _sum_rates(block_results: list[dict], key: str) -> dict:
    valid = sum(r[key]["valid"] for r in block_results)
    total = sum(r[key]["total"] for r in block_results)
    return {"valid": valid, "total": total, "rate": (valid / total) if total else 1.0}


def _sum_verdicts(block_results: list[dict], key: str) -> dict:
    verdicts = [status for r in block_results for status in r[key]["verdicts"]]
    supported = sum(1 for status in verdicts if status == "supported")
    return {
        "supported": supported,
        "total": len(verdicts),
        "rate": (supported / len(verdicts)) if verdicts else 1.0,
    }
