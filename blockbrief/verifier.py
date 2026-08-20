"""Verifier: the truthfulness gate.

Citation resolution happens in code; claim-support entailment happens at the
judge boundary, with a deterministic quote-overlap fallback. Numbers are
checked deterministically against the stats before the judge: a claim whose
counts do not appear in the snapshot table is near_miss, because the PRD's
deterministic-first rule means the LLM must never be trusted to verify SQL
numbers on its own.
"""

from __future__ import annotations

import re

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

    if stats is not None and not _claim_numbers_match_stats(finding, stats):
        return Verdict(
            status="near_miss",
            reason="claim numbers do not match the deterministic stats table",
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
        and _snippet_matches(ref.snippet, r)
        for r in records
    )


def _snippet_matches(snippet: str, record: dict) -> bool:
    """The quoted snippet must appear in the row's citable text.

    311 descriptors are often generic ("Other", "N/A"); the label is part of
    the source too, so a snippet that matches either field counts as a match.
    """
    if snippet in record["description"]:
        return True
    return bool(record.get("label")) and snippet in record["label"]


def _quote_overlap(finding: Finding) -> bool:
    return any(
        ref.snippet and finding.claim and (finding.claim in ref.snippet or ref.snippet in finding.claim)
        for ref in finding.evidence_refs
    )


def _claim_numbers_match_stats(finding: Finding, stats: dict) -> bool:
    """Every count the claim states must exist verbatim in the stats table.

    Counts below 100 are ignored (phrases like "12 months" are not claims).
    This is the deterministic-first rule: the LLM judge may not be the only
    authority on SQL numbers.
    """
    stats_values = _stats_values(stats)
    return all(number in stats_values for number in _claim_numbers(finding.claim))


def _claim_numbers(claim: str) -> set:
    numbers = set()
    text = claim or ""
    for match in re.finditer(r"\d+(?:,\d{3})*(?:\.\d+)?", text):
        prefix = text[max(0, match.start() - 40) : match.start()]
        if re.search(r"\bzip\b", prefix, re.IGNORECASE):
            continue  # "ZIP 10025" style codes are not claim counts
        raw = match.group(0)
        value = float(raw.replace(",", ""))
        if value.is_integer():
            value = int(value)
        if isinstance(value, int) and (value < 100 or 1900 <= value <= 2100):
            # "12 months" phrases and years ("June 2026") are not claim counts.
            continue
        if value == 311 and re.search(
            r"\b(?:complaint|request|calls?|tickets?|services?|system|reports?)\b",
            text[match.end() : match.end() + 40],
            re.IGNORECASE,
        ):
            # NYC's 311 service line is a proper noun ("the most common 311
            # complaint type"), not a claimed count.
            continue
        numbers.add(value)
    return numbers


def _stats_values(stats: dict) -> set:
    values = set()

    def collect(node) -> None:
        if isinstance(node, dict):
            for value in node.values():
                collect(value)
        elif isinstance(node, list):
            for value in node:
                collect(value)
        elif isinstance(node, (int, float)):
            values.add(node)

    collect(stats)
    return values


def _finding_payload(finding: Finding, stats: dict | None = None) -> dict:
    payload = {
        "claim": finding.claim,
        "confidence": finding.confidence,
        "evidence_refs": [vars(ref) for ref in finding.evidence_refs],
    }
    if stats is not None:
        payload["stats"] = stats
    return payload
