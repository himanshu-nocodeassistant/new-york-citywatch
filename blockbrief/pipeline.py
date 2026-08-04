"""Primary seam: generate_brief(place_key, snapshot_manifest) -> Brief."""

from __future__ import annotations

from blockbrief import gateway, retriever, stats
from blockbrief.brief import Brief, EvidenceRef, PlaceKey
from blockbrief.composer import compose
from blockbrief.verifier import verify


def generate_brief(place_key: PlaceKey, manifest_path: str, llm) -> Brief:
    manifest = gateway.load_manifest(manifest_path)
    records = gateway.load_records(manifest_path)
    local_records = [
        r
        for r in records
        if r["zip_code"] == place_key.zip_code and r["community_district"] == place_key.community_district
    ]

    snapshot_table = stats.snapshot_stats(local_records)
    evidence = retriever.retrieve(local_records, k=20)
    context = {
        "place": {"zip_code": place_key.zip_code, "community_district": place_key.community_district},
        "snapshot": {
            "snapshot_date": manifest["snapshot_date"],
            "version": manifest["version"],
            "model_version": manifest.get("model_version"),
        },
        "stats": snapshot_table,
        "evidence": evidence,
    }

    composed = compose(context, llm)

    kept_findings = []
    caveats = list(composed.caveats)
    for finding in composed.findings:
        verdict = verify(finding, local_records, llm)
        if verdict.status == "supported":
            kept_findings.append(finding)
        else:
            caveats.append(f"Dropped finding ({verdict.status}): {finding.claim}")

    return Brief(
        place_key=place_key,
        snapshot_manifest=manifest["snapshot_date"],
        summary=composed.summary,
        snapshot_table=snapshot_table,
        findings=kept_findings,
        caveats=caveats,
        sources=_collect_sources(kept_findings),
    )


def _collect_sources(findings) -> list[EvidenceRef]:
    seen = {}
    for finding in findings:
        for ref in finding.evidence_refs:
            seen[(ref.dataset, ref.row_id)] = ref
    return sorted(seen.values(), key=lambda r: (r.dataset, r.row_id))
