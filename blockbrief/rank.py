"""Finding ranking rubric (PRD section 12) — deterministic, no LLM.

Each candidate finding gets a 0..1 score from five factors:

- recency: last-12-month vs previous-12-month counts for the finding's label;
- relative lift: actual/expected vs the pinned borough baseline;
- source-stream diversity: distinct datasets behind the finding (Strong = 2);
- severity class: a small, documented keyword table for complaint/violation
  types (an approximation for the POC, refined with Phase 1 reference data);
- citation strength: recency and snippet quality of the cited rows.

The composer is prompted with ``label_rank`` scores; the pipeline re-ranks
composed findings with :func:`rank_findings` so the rendered report's order
is deterministic and capped at the PRD's 8-finding budget.
"""

from __future__ import annotations

from blockbrief.brief import Finding

WEIGHTS = {
    "recency": 0.3,
    "lift": 0.3,
    "diversity": 0.2,
    "severity": 0.1,
    "citation_strength": 0.1,
}

# Severity by keyword in the record label (uppercased). POC approximation of
# housing-code seriousness; documented so it can be replaced by a reference
# table in Phase 1 without touching the rubric shape.
SEVERITY = [
    ("HEAT", 0.9),
    ("DEMOLITION", 0.9),
    ("ELEVATOR", 0.85),
    ("MOLD", 0.85),
    ("WATER LEAK", 0.8),
    ("PLUMBING", 0.7),
    ("RODENT", 0.6),
    ("ALTERATION", 0.5),
    ("NOISE", 0.35),
    ("PAINT", 0.3),
    ("SELF-CLOSING", 0.3),
    ("SIGN", 0.3),
]
DEFAULT_SEVERITY = 0.5

LABEL_WEIGHT = WEIGHTS["recency"] + WEIGHTS["lift"] + WEIGHTS["severity"]


def label_rank_scores(stats: dict) -> dict:
    """Per-label composite (recency + lift + severity) for composer prompting.

    Keys are ``dataset:label`` (labels are not unique across datasets). The
    score is the weighted mean of the three label-level factors.
    """
    scores: dict[str, float] = {}
    windows = stats.get("windows", {})
    current = windows.get("12m", {}).get("by_label", {})
    previous = windows.get("previous_12m", {}).get("by_label", {})
    baseline = stats.get("baseline", {}).get("by_label", {})
    for dataset, label in _label_keys(stats):
        key = f"{dataset}:{label}"
        recency = _recency_score(current.get(label, 0), previous.get(label, 0))
        lift = _lift_score(_lift_value(baseline.get(key)))
        severity = _severity_score(label)
        scores[key] = round(
            (WEIGHTS["recency"] * recency + WEIGHTS["lift"] * lift + WEIGHTS["severity"] * severity) / LABEL_WEIGHT,
            3,
        )
    return scores


def rank_findings(findings: list[Finding], stats: dict, records: list[dict], k: int = 8) -> list[Finding]:
    """Score findings, sort by rubric (stable on original order), cap at top-k."""
    scored = [(score_finding(finding, stats, records), index, finding) for index, finding in enumerate(findings)]
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [finding for _, _, finding in scored[:k]]


def score_finding(finding: Finding, stats: dict, records: list[dict]) -> float:
    """0..1 composite rubric score for one finding."""
    label = _label_for(finding, records)
    windows = stats.get("windows", {})
    current = windows.get("12m", {}).get("by_label", {})
    previous = windows.get("previous_12m", {}).get("by_label", {})
    baseline = stats.get("baseline", {}).get("by_label", {})

    recency = _recency_score(current.get(label, 0), previous.get(label, 0))
    lift = _lift_score(_lift_value(baseline.get(f"{_dataset_of(finding, records)}:{label}")))
    diversity = min(len({ref.dataset for ref in finding.evidence_refs}) / 2, 1.0)
    severity = _severity_score(label)
    citation_strength = _citation_strength(finding, records)

    return round(
        WEIGHTS["recency"] * recency
        + WEIGHTS["lift"] * lift
        + WEIGHTS["diversity"] * diversity
        + WEIGHTS["severity"] * severity
        + WEIGHTS["citation_strength"] * citation_strength,
        4,
    )


def _label_keys(stats: dict) -> set[tuple[str, str]]:
    """Dataset-attributed labels come from the baseline table (labels are not
    unique across datasets, and windows are flat counters)."""
    keys = set()
    baseline = stats.get("baseline", {}).get("by_label", {})
    for key in baseline:
        if ":" in key:
            dataset, _, label = key.partition(":")
            keys.add((dataset, label))
    return keys


def _label_for(finding: Finding, records: list[dict]) -> str:
    ref = finding.evidence_refs[0]
    for record in records:
        if record["dataset"] == ref.dataset and record["row_id"] == ref.row_id:
            return record["label"]
    return ""


def _dataset_of(finding: Finding, records: list[dict]) -> str:
    ref = finding.evidence_refs[0]
    for record in records:
        if record["dataset"] == ref.dataset and record["row_id"] == ref.row_id:
            return record["dataset"]
    return ref.dataset


def _recency_score(current: int, previous: int) -> float:
    total = current + previous
    if total == 0:
        return 0.5  # no signal — neutral
    if previous == 0:
        return 1.0
    return current / total


def _lift_value(entry) -> float | None:
    if not entry:
        return None
    return entry.get("lift")


def _lift_score(lift: float | None) -> float:
    if lift is None:
        return 0.5
    return max(min(lift / 3.0, 1.0), 0.0)


def _severity_score(label: str) -> float:
    text = (label or "").upper()
    for keyword, score in SEVERITY:
        if keyword in text:
            return score
    return DEFAULT_SEVERITY


def _citation_strength(finding: Finding, records: list[dict]) -> float:
    if not finding.evidence_refs:
        return 0.5
    dates = [ref.date for ref in finding.evidence_refs if ref.date]
    latest = max(dates) if dates else ""
    record_dates = [r["created_date"] for r in records if r["created_date"]]
    newest = max(record_dates) if record_dates else ""
    recency_ok = 1.0 if latest and newest and latest >= _shift_months(newest, -12) else 0.5
    snippet_ok = sum(1.0 if len(ref.snippet) >= 20 else 0.5 for ref in finding.evidence_refs)
    return round((recency_ok + snippet_ok / len(finding.evidence_refs)) / 2, 4)


def _shift_months(date: str, delta_months: int) -> str:
    year, month = (int(part) for part in date.split("-")[:2])
    month += delta_months
    while month <= 0:
        month += 12
        year -= 1
    while month > 12:
        month -= 12
        year += 1
    return f"{year:04d}-{month:02d}-01"
