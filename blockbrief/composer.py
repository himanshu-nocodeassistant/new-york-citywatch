"""Brief Composer: one LLM call per report, retrieval-only context.

The LLM client is injected at the system boundary (see mocking policy in
PRD section 15); tests substitute a pinned double.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from blockbrief.brief import EvidenceRef, Finding


@dataclass
class ComposerOutput:
    summary: str
    findings: list[Finding] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)


def compose(context: dict, llm) -> ComposerOutput:
    raw = llm.compose_brief(context)
    findings = [_parse_finding(item) for item in raw.get("findings", [])]
    return ComposerOutput(
        summary=raw.get("summary", ""),
        findings=findings,
        caveats=list(raw.get("caveats", [])),
    )


def _parse_finding(item: dict) -> Finding:
    return Finding(
        claim=item["claim"],
        evidence_refs=[EvidenceRef(**ref) for ref in item["evidence_refs"]],
        confidence=item["confidence"],
        timeframe=item.get("timeframe"),
    )
