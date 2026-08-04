"""Core domain types shared across modules (see PRD section 10 vocabulary)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class PlaceKey:
    zip_code: str
    community_district: str
    # (min_lat, min_lon, max_lat, max_lon). Reserved for the ingest-time
    # snapshot-manifest writer (Day 6 eval-block ingestion); the resolver
    # does not fabricate geometry, so Day 3 keys carry bbox=None.
    bbox: tuple | None = None


@dataclass(frozen=True)
class EvidenceRef:
    dataset: str
    row_id: str
    url: str
    snippet: str
    date: str | None = None


@dataclass(frozen=True)
class Finding:
    claim: str
    evidence_refs: list[EvidenceRef]
    confidence: str
    timeframe: str | None = None


@dataclass(frozen=True)
class Brief:
    place_key: PlaceKey
    snapshot_manifest: str
    summary: str
    snapshot_table: dict
    findings: list[Finding]
    caveats: list[str]
    sources: list[EvidenceRef] = field(default_factory=list)
    # Header metadata (PRD section 11): pinned at brief generation from the
    # snapshot manifest so the rendered report can date and version itself.
    snapshot_version: str = ""
    model_version: str = ""


@dataclass(frozen=True)
class Verdict:
    status: str
    reason: str = ""
