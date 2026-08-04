"""Evidence Retriever: deterministic top-K by recency for the POC slice."""

from __future__ import annotations


def retrieve(records: list[dict], k: int = 20) -> list[dict]:
    return sorted(records, key=lambda r: r["created_date"], reverse=True)[:k]
