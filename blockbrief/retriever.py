"""Evidence Retriever: deterministic structured filters + recency, top-K.

The retriever takes records that are already place-key-scoped by the
Location Resolver and returns the top-K candidates for the composer, ranked
by recency (created_date descending; rows with missing dates rank last and
are never dropped from a full pass). Filters are structured (dataset,
record_type, since) plus a plain-text ``topic`` match on label/description
(case-insensitive; every token must match). No LLM, no web, no guessing.

POC note: FTS5-backed full-text search lands with the Day 6 corpus indexer
(SQLite); topic matching here is a deterministic token substring match so
the retrieval-only-context contract is testable today.
"""

from __future__ import annotations


def retrieve(
    records: list[dict],
    k: int = 20,
    topic: str | None = None,
    dataset: str | None = None,
    record_type: str | None = None,
    since: str | None = None,
) -> list[dict]:
    candidates = [
        r
        for r in records
        if (dataset is None or r["dataset"] == dataset)
        and (record_type is None or r["record_type"] == record_type)
        and (since is None or (r["created_date"] and r["created_date"] >= since))
        and (topic is None or _matches_topic(r, topic))
    ]
    return sorted(candidates, key=lambda r: r["created_date"], reverse=True)[:k]


def _matches_topic(record: dict, topic: str) -> bool:
    haystack = f"{record['label']} {record['description']}".lower()
    tokens = [token for token in topic.lower().split() if token]
    return all(token in haystack for token in tokens)
