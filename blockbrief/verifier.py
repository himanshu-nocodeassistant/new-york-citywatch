"""Verifier: the truthfulness gate.

Citation resolution happens in code; claim-support entailment happens at the
judge boundary, with a deterministic quote-overlap fallback.
"""

from __future__ import annotations

from blockbrief.brief import EvidenceRef, Finding, Verdict

VALID_JUDGE_STATUSES = {"supported", "contradicted", "absent", "near_miss"}


def verify(finding: Finding, records: list[dict], llm, stats: dict | None = None) -> Verdict:
    if finding.confidence == "Speculative":
        return Verdict(status="rejected", reason="speculative confidence never reaches findings")

    for ref in finding.evidence_refs:
        if not _resolves(ref, records):
            return Verdict(status="ref_unresolved", reason=f"evidence ref {ref.dataset}:{ref.row_id} does not resolve")

    if finding.confidence == "Strong":
        datasets = {ref.dataset for ref in finding.evidence_refs}
        if len(datasets) < 2:
            return Verdict(
                status="rejected",
                reason="Strong confidence requires >= 2 independent evidence streams (distinct datasets)",
            )

    judge = llm.judge_entailment(_finding_payload(finding, stats))
    status = (judge or {}).get("status")
    if status not in VALID_JUDGE_STATUSES:
        status = "supported" if _quote_overlap(finding) else "near_miss"
    return Verdict(status=status)


def _resolves(ref: EvidenceRef, records: list[dict]) -> bool:
    return any(
        r["dataset"] == ref.dataset
        and r["row_id"] == ref.row_id
        and ref.snippet in r["description"]
        for r in records
    )


def _quote_overlap(finding: Finding) -> bool:
    return any(
        ref.snippet and finding.claim and (finding.claim in ref.snippet or ref.snippet in finding.claim)
        for ref in finding.evidence_refs
    )


def _finding_payload(finding: Finding, stats: dict | None = None) -> dict:
    payload = {
        "claim": finding.claim,
        "confidence": finding.confidence,
        "evidence_refs": [vars(ref) for ref in finding.evidence_refs],
    }
    if stats is not None:
        payload["stats"] = stats
    return payload
