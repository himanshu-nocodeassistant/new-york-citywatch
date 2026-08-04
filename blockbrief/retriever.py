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
    label: str | None = None,
) -> list[dict]:
    candidates = [
        r
        for r in records
        if (dataset is None or r["dataset"] == dataset)
        and (record_type is None or r["record_type"] == record_type)
        and (since is None or (r["created_date"] and r["created_date"] >= since))
        and (label is None or r["label"] == label)
        and (topic is None or _matches_topic(r, topic))
    ]
    return sorted(candidates, key=lambda r: r["created_date"], reverse=True)[:k]


def _matches_topic(record: dict, topic: str) -> bool:
    haystack = f"{record['label']} {record['description']}".lower()
    tokens = [token for token in topic.lower().split() if token]
    return all(token in haystack for token in tokens)


def retrieve_for_stats(
    records: list[dict],
    stats: dict,
    k: int = 10,
    max_labels: int = 6,
    per_label: int = 2,
) -> list[dict]:
    """Stats-aware evidence pool: top labels get fresh rows, then fill by recency.

    Recency-only top-K is wrong for real data: the newest rows are usually one
    dominant label (e.g. Illegal Parking), leaving the composer unable to cite
    the prominent labels the stats surface. This spreads the pool across the
    top ``max_labels`` 12-month labels (up to ``per_label`` rows each, newest
    first) and fills the rest with the most recent rows — so findings about
    heat, violations, and permits all have citable evidence.
    """
    by_label = stats.get("windows", {}).get("12m", {}).get("by_label", {})
    top_labels = [label for label, _ in sorted(by_label.items(), key=lambda item: -item[1])[:max_labels]]
    picked: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for label in top_labels:
        for row in retrieve(records, k=per_label, label=label):
            if not row.get("created_date"):
                continue
            key = (row["dataset"], row["row_id"])
            if key not in seen:
                seen.add(key)
                picked.append(row)
        if len(picked) >= k:
            break
    if len(picked) < k:
        for row in retrieve(records, k=k):
            if not row.get("created_date"):
                continue
            key = (row["dataset"], row["row_id"])
            if key not in seen:
                seen.add(key)
                picked.append(row)
            if len(picked) >= k:
                break
    return picked[:k]
