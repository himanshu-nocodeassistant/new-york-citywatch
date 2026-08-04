"""Stats Engine: deterministic aggregates. No LLM here, ever."""

from __future__ import annotations

from collections import Counter


def snapshot_stats(records: list[dict]) -> dict:
    return {
        "total_records": len(records),
        "by_dataset": dict(Counter(r["dataset"] for r in records)),
        "by_label": dict(Counter(r["label"] for r in records)),
        "complaints": sum(1 for r in records if r["record_type"] == "complaint"),
        "violations": sum(1 for r in records if r["record_type"] == "violation"),
        "permits": sum(1 for r in records if r["record_type"] == "permit"),
    }
