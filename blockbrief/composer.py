"""Brief Composer: one LLM call per report, retrieval-only context.

The LLM client is injected at the system boundary (see mocking policy in
PRD section 15); tests substitute a pinned double. The production client
contract is one call at temperature 0 with strict JSON output.

The composer validates the strict JSON contract from PRD section 10 —
``summary``, ``snapshot_refs``, ``findings[{claim, evidence_refs,
confidence, timeframe}]``, ``caveats`` — and refuses malformed output with
``ComposerError`` rather than salvaging partial JSON. Findings keep the
order the model returned; ranking is computed in the Stats Engine, never
invented here. Citation support itself is the verifier's job: the composer
only guarantees structure and that every ref carries provenance.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from blockbrief.brief import EvidenceRef, Finding

REQUIRED_KEYS = ("summary", "snapshot_refs", "findings", "caveats")
CONFIDENCES = {"Strong", "Moderate", "Speculative"}
REF_KEYS = ("dataset", "row_id", "url", "snippet")


class ComposerError(ValueError):
    """Raised when the LLM response violates the strict JSON contract."""


@dataclass
class ComposerOutput:
    summary: str
    snapshot_refs: list[EvidenceRef] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)


def compose(context: dict, llm) -> ComposerOutput:
    raw = llm.compose_brief(context)
    _validate(raw)
    findings = [_parse_finding(item) for item in raw.get("findings", [])]
    return ComposerOutput(
        summary=raw.get("summary", ""),
        snapshot_refs=[EvidenceRef(**ref) for ref in raw.get("snapshot_refs", [])],
        findings=findings,
        caveats=list(raw.get("caveats", [])),
    )


def _validate(raw) -> None:
    if not isinstance(raw, dict):
        raise ComposerError("composer output must be a JSON object")
    missing = [key for key in REQUIRED_KEYS if key not in raw]
    if missing:
        raise ComposerError(f"composer output missing required key(s): {missing}")
    if not isinstance(raw["summary"], str) or not raw["summary"]:
        raise ComposerError("summary must be a non-empty string")
    if not isinstance(raw["caveats"], list) or not all(isinstance(item, str) for item in raw["caveats"]):
        raise ComposerError("caveats must be a list of strings")
    if not isinstance(raw["snapshot_refs"], list):
        raise ComposerError("snapshot_refs must be a list")
    for ref in raw["snapshot_refs"]:
        _validate_ref(ref, "snapshot_refs")
    if not isinstance(raw["findings"], list):
        raise ComposerError("findings must be a list")
    for item in raw["findings"]:
        _validate_finding(item)


def _validate_finding(item) -> None:
    if not isinstance(item, dict):
        raise ComposerError("findings entries must be objects")
    if not isinstance(item.get("claim"), str) or not item["claim"]:
        raise ComposerError("finding claim must be a non-empty string")
    if item.get("confidence") not in CONFIDENCES:
        raise ComposerError(f"finding confidence must be one of {sorted(CONFIDENCES)}")
    refs = item.get("evidence_refs")
    if not isinstance(refs, list) or not refs:
        raise ComposerError("finding must carry at least one evidence_ref")
    for ref in refs:
        _validate_ref(ref, "evidence_refs")
    timeframe = item.get("timeframe")
    if timeframe is not None and not isinstance(timeframe, str):
        raise ComposerError("finding timeframe must be a string or absent")


def _validate_ref(ref, where: str) -> None:
    if not isinstance(ref, dict):
        raise ComposerError(f"{where} entries must be objects")
    missing = [key for key in REF_KEYS if key not in ref]
    if missing:
        raise ComposerError(f"{where} entry missing key(s): {missing}")
    for key in REF_KEYS:
        if not isinstance(ref[key], str) or not ref[key]:
            raise ComposerError(f"{where} entry {key} must be a non-empty string")


def _parse_finding(item: dict) -> Finding:
    return Finding(
        claim=item["claim"],
        evidence_refs=[EvidenceRef(**ref) for ref in item["evidence_refs"]],
        confidence=item["confidence"],
        timeframe=item.get("timeframe"),
    )
