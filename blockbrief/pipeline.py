"""Primary seam: generate_brief(place_key, snapshot_manifest) -> Brief."""

from __future__ import annotations

from blockbrief import gateway, location, retriever, stats
from blockbrief.brief import Brief, EvidenceRef, PlaceKey
from blockbrief.composer import ComposerError, compose
from blockbrief.verifier import verify


def generate_brief(place_key: PlaceKey, manifest_path: str, llm) -> Brief:
    manifest = gateway.load_manifest(manifest_path)
    records = gateway.load_records(manifest_path)
    local_records = location.records_for(place_key, records)

    snapshot_table = stats.snapshot_stats(place_key, manifest_path)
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

    try:
        composed = compose(context, llm)
    except ComposerError as exc:
        return Brief(
            place_key=place_key,
            snapshot_manifest=manifest["snapshot_date"],
            snapshot_version=manifest.get("version", ""),
            model_version=manifest.get("model_version", ""),
            summary="",
            snapshot_table=snapshot_table,
            findings=[],
            caveats=[f"Composer response was invalid and no brief could be built: {exc}"],
            sources=[],
        )

    kept_findings = []
    caveats = list(composed.caveats)
    for finding in composed.findings:
        verdict = verify(finding, local_records, llm)
        if verdict.status == "supported":
            kept_findings.append(finding)
        else:
            caveats.append(f"Dropped finding ({verdict.status}): {finding.claim}")

    for ref in composed.snapshot_refs:
        if not _resolves_ref(ref, local_records):
            caveats.append(f"Dropped snapshot reference ({ref.dataset}:{ref.row_id}) — does not resolve")

    return Brief(
        place_key=place_key,
        snapshot_manifest=manifest["snapshot_date"],
        snapshot_version=manifest.get("version", ""),
        model_version=manifest.get("model_version", ""),
        summary=composed.summary,
        snapshot_table=snapshot_table,
        findings=kept_findings,
        caveats=caveats,
        sources=_collect_sources(kept_findings, composed.snapshot_refs, local_records),
    )


def _collect_sources(findings, snapshot_refs: list[EvidenceRef], records) -> list[EvidenceRef]:
    seen = {}
    for finding in findings:
        for ref in finding.evidence_refs:
            seen[(ref.dataset, ref.row_id)] = ref
    for ref in snapshot_refs:
        if _resolves_ref(ref, records):
            seen.setdefault((ref.dataset, ref.row_id), ref)
    return sorted(seen.values(), key=lambda r: (r.dataset, r.row_id))


def _resolves_ref(ref: EvidenceRef, records) -> bool:
    return any(
        r["dataset"] == ref.dataset
        and r["row_id"] == ref.row_id
        and ref.snippet in r["description"]
        for r in records
    )
