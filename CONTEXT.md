# City Watch — Block Briefs (POC)

A research agent that turns NYC public data into a cited **block diagnosis brief**. This week's goal is de-risking: prove the report format and the truthfulness gate are worth building, not the full product.

See [PRD.md](PRD.md) for the full spec (Draft v3).

## Current status (2026-08-04)

First TDD vertical slice complete, and **Day 1–2 is now done**: real Socrata
ingestion lives behind the Data Gateway (311 `erm2-nwe9`, DOB `ipu4-2q9a`,
HPD `wvxf-dwi5`) with incremental sync by created date, written test-first at
the gateway seam (21/21 tests green). Next slice: **Day 3 — Location Resolver
edge cases + borough baselines**. See PRD §0 for the resume point and
build-plan progress.

## Domain vocabulary

- **place key** — ZIP + community district (+ bounding box); the canonical input to retrieval and stats.
- **snapshot manifest** — pinned record of dataset versions/dates backing a report.
- **evidence_ref** — dataset + row id + URL + date; the smallest unit a finding may cite.
- **finding** — claim + evidence_refs + confidence + timeframe (a claim alone is not a finding).
- **brief** — the rendered report: summary, snapshot table, ranked findings, caveats, sources.
- **verdict** — verifier outcome: supported / contradicted / absent / near-miss / ref_unresolved / rejected.

## Test seams (confirmed 2026-08-04)

1. **Brief generation (primary):** `generate_brief(place_key, snapshot_manifest) -> Brief` — the whole pipeline, end-to-end against fixture snapshots.
2. **Verifier (risk-critical):** `verify(finding) -> Verdict` — the truthfulness gate, tested with curated claim categories.
3. **Data Gateway (Day 1–2 slice):** `fetch(dataset, filters) -> records` — SoQL filters, pagination, incremental sync, and schema normalization, tested against fixture Socrata responses (one per endpoint).

Tests live only at these seams. No module-internal tests, no private-method tests, no database-side assertions.

## Running tests

```bash
python3 -m unittest discover -s tests -t .
```

## Mocking policy

Fixtures at system boundaries only: the Socrata API (fixture snapshot files), the LLM API (`FakeLlm` in `tests/support.py`), and time. Internal modules are never mocked.
