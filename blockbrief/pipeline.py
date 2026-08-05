"""Primary seam: generate_brief(place_key, snapshot_manifest, llm) -> Brief."""

from __future__ import annotations

from blockbrief import corpus, gateway, location, retriever, stats
from blockbrief.brief import Brief, EvidenceRef, PlaceKey
from blockbrief.composer import ComposerError, compose
from blockbrief.rank import label_rank_scores, rank_findings
from blockbrief.verifier import verify


def generate_brief(
    place_key: PlaceKey,
    manifest_path: str,
    llm,
    corpus_path: str | None = None,
    max_findings: int = 8,
) -> Brief:
    """Generate a brief from a place key + snapshot manifest.

    ``llm`` is the injected boundary (composer + judge). ``corpus_path`` is an
    optional FTS5 corpus database used as the retrieval backend; otherwise the
    in-memory retriever runs. ``max_findings`` enforces the PRD call budget
    (one judge call per finding, capped at 8) *before* verification.
    """
    return build_brief(place_key, manifest_path, llm, corpus_path=corpus_path, max_findings=max_findings)[2]


def build_context(
    place_key: PlaceKey,
    manifest_path: str,
    corpus_path: str | None = None,
) -> tuple[dict, list[dict], list[dict], dict]:
    """Build the retrieval-only composer context (PRD guardrail 1).

    Returns ``(context, records, local_records, snapshot_table)`` so the eval
    harness can measure pre- and post-verifier precision on exactly the same
    context the pipeline uses, without duplicating the context construction.
    """
    manifest = gateway.load_manifest(manifest_path)
    records = gateway.load_records(manifest_path)
    local_records = location.records_for(place_key, records)

    snapshot_table = stats.snapshot_stats(place_key, manifest_path)
    context_stats = stats.condense_stats(snapshot_table)
    # Findings are bounded by coverage: rows with missing dates or dates in the
    # partial snapshot month stay in stats totals but are never handed to the
    # composer as citable evidence (guardrail 10 — claims are bounded by the
    # completed-month windows the stats report).
    window_start, window_end = stats.window_bounds(manifest["snapshot_date"], months=12)
    if corpus_path:
        evidence = corpus.search(
            corpus_path,
            k=10,
            place_key=place_key,
            since=window_start,
            until=window_end,
        )
    else:
        window_eligible = [
            r
            for r in local_records
            if r.get("created_date") and window_start <= r["created_date"] < window_end
        ]
        evidence = retriever.retrieve_for_stats(window_eligible, context_stats, k=10)
    context = {
        "place": {"zip_code": place_key.zip_code, "community_district": place_key.community_district},
        "snapshot": {
            "snapshot_date": manifest["snapshot_date"],
            "version": manifest["version"],
            "model_version": manifest.get("model_version"),
            "label_rank": label_rank_scores(context_stats),
            "top_facts": stats.top_facts(context_stats),
        },
        "stats": context_stats,
        "evidence": evidence,
    }
    return context, records, local_records, snapshot_table


def build_brief(
    place_key: PlaceKey,
    manifest_path: str,
    llm,
    corpus_path: str | None = None,
    max_findings: int = 8,
    compose_response: dict | None = None,
) -> tuple[dict, object, Brief, dict]:
    """Full generation: context -> compose -> rank -> verify -> Brief.

    Returns ``(context, composed, brief, verdicts)``; ``composed`` is None when
    the composer response was invalid, and ``verdicts`` maps id(finding) to the
    verifier status for every finding that was evaluated (pre-drops), so eval
    can report post-verifier precision honestly.
    """
    context, records, local_records, snapshot_table = build_context(place_key, manifest_path, corpus_path=corpus_path)
    manifest = gateway.load_manifest(manifest_path)

    try:
        composed = _compose_with_retry(context, llm, compose_response, snapshot_table)
    except ComposerError as exc:
        brief = Brief(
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
        return context, None, brief, {}

    kept_findings: list = []
    caveats = list(composed.caveats)
    caveats.append(
        f"Snapshot numbers are computed from all {snapshot_table.get('total_records')} "
        "records for this block; the evidence rows cited by findings are a sample "
        "used for citation, not the source of the counts."
    )
    verdicts: dict[int, str] = {}
    # Rank by the deterministic rubric (recency, lift, diversity, severity,
    # citation strength) and cap before any judge call: the composer may return
    # more than the budget, but the verifier never spends more than 8 calls.
    for finding in rank_findings(composed.findings, snapshot_table, local_records, k=max_findings):
        verdict = verify(finding, local_records, llm, stats=context["stats"])
        verdicts[id(finding)] = verdict.status
        if verdict.status == "supported":
            kept_findings.append(finding)
        else:
            caveats.append(f"Dropped finding ({verdict.status}): {finding.claim}")

    for ref in composed.snapshot_refs:
        if not _resolves_ref(ref, local_records):
            caveats.append(f"Dropped snapshot reference ({ref.dataset}:{ref.row_id}) — does not resolve")

    brief = Brief(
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
    return context, composed, brief, verdicts


def _compose_with_retry(context: dict, llm, compose_response: dict | None, snapshot_table: dict):
    """One retry when a data-rich block yields no findings.

    Transient model failures (invalid JSON or an empty findings list) would
    otherwise zero out an entire brief for no reason; retrying once is cheap
    production behavior. Pinned offline responses and genuinely thin blocks
    are never retried.
    """
    total = snapshot_table.get("total_records") or 0
    for attempt in range(2):
        try:
            composed = (
                compose(context, llm)
                if compose_response is None
                else compose(context, _PinnedLlm(compose_response))
            )
        except ComposerError:
            if attempt == 0 and total >= 10 and compose_response is None:
                continue
            raise
        if composed.findings or total < 10 or attempt == 1:
            return composed
    return composed


class _PinnedLlm:
    """Compose-only shim so eval can inject a pinned response per block."""

    def __init__(self, response: dict):
        self.response = response

    def compose_brief(self, context: dict) -> dict:
        return self.response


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
        and _snippet_matches(ref.snippet, r)
        for r in records
    )


def _snippet_matches(snippet: str, record: dict) -> bool:
    if snippet in record["description"]:
        return True
    return bool(record.get("label")) and snippet in record["label"]
