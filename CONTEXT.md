# City Watch — Block Briefs (POC)

A research agent that turns NYC public data into a cited **block diagnosis brief**. This week's goal is de-risking: prove the report format and the truthfulness gate are worth building, not the full product.

See [PRD.md](PRD.md) for the full spec (Draft v3).

## Current status (2026-08-04)

First TDD vertical slice complete; **Days 1–5 are now done** (73/73 tests
green). Real Socrata ingestion lives behind the Data Gateway (311 `erm2-nwe9`,
DOB `ipu4-2q9a`, HPD `wvxf-dwi5`) with incremental sync by created date;
the **Location Resolver** validates place keys and handles ZIPs spanning
multiple community districts; the **Stats Engine** computes calendar-window
aggregates (3/6/12 months + previous 12 months), a monthly trend, and
borough-baseline expected counts and lift; the **Evidence Retriever**
filters and ranks top-K rows by recency; the **Brief Composer** enforces the
strict-JSON contract and refuses malformed output; the **Verifier** enforces
the Strong-tier rule (≥ 2 independent evidence streams); and
`render(brief)` emits escaped HTML with header metadata, human-readable
source links, the standing coverage caveat, and a deterministic
what-changed diff. Next slice: **Day 6 — Eval harness**. See PRD §0 for the
build-plan progress.

## Day 3 notes (Location Resolver + borough baselines)

- `place_key(zip, community_district) -> PlaceKey` (in `blockbrief/location.py`)
  normalizes input and **errors rather than guesses**: 5-digit NYC-prefix ZIPs
  only (100–104, 110–114, 116), `^(MN|BX|BK|QN|SI)\d{2}$` CDs, district ranges
  per borough (BX 12, BK 18, MN 12, QN 14, SI 3), and — for ZIPs in the
  reference table — the CD must be one of the ZIP's known districts. 10025
  spans MN07 + MN09; each side is a distinct place key and `records_for`
  matches ZIP + CD exactly, so one side never leaks into the other.
- Reference geography is pinned in `blockbrief/location_reference.json` and
  was verified against public NYC sources (CB6 ZIP list for 11217 → BK06,
  CB4 statement for 10001 → MN04, UWS/CD7 + Morningside Heights/CD9 for
  10025). The rich-block fixture was corrected from the fictional BK08 to
  the real BK06.
- `snapshot_stats(place_key, manifest) -> Stats` now returns `total_records`,
  `by_dataset`, `by_label`, record-type counts, `windows` (3m/6m/12m +
  previous_12m, calendar months ending at the snapshot date), `monthly_trend`
  (six completed months), and `baseline`. Baselines are **pinned aggregates in
  the manifest** (borough totals per dataset/label + housing-unit
  denominators, `window_months: 12`), computed at ingest from full borough
  data — never from the stored block subset. Expected = borough total ×
  place/borough housing-unit share; lift = actual/expected (2 dp; `None`
  when no baseline exists). Label-level baselines are keyed
  `dataset:label` because labels are not unique across datasets.
- `PlaceKey.bbox` exists but is `None` in Day 3: geometry is reserved for the
  ingest-time manifest writer (Day 6 eval-block ingestion); the resolver does
  not fabricate it. Small-cell suppression (guardrail 9) is also deferred
  with the privacy pass.
- Windows and the monthly trend use **completed calendar months ending at
  the snapshot date** — a mid-month snapshot excludes its own partial month,
  and missing `created_date` rows count in totals but never in windows or
  baselines (pinned by the edge-block fixture).
- Known gaps live in PRD §0: the ZIP→CD reference table covers only 3 ZIPs
  (full mapping is a Phase 1 reference-data task); baseline numbers and bbox
  are populated by the Day 6 manifest writer; small-cell suppression is
  deferred to the privacy pass.

## Day 4 notes (Retriever + Composer)

- `retrieve(records, k=20, topic=None, dataset=None, record_type=None,
  since=None)` (new seam, `tests/test_retriever.py`): deterministic
  structured filters + plain-text topic match (case-insensitive, every token
  must match) + recency ranking, top-K. Rows with missing `created_date`
  rank last. Records are already place-key-scoped by the resolver, so the
  PRD's `retrieve(place_key, topic, k)` is realized as records + filters.
- `compose(context, llm)` now validates the strict JSON contract
  (`summary`, `snapshot_refs`, `findings[{claim, evidence_refs, confidence,
  timeframe}]`, `caveats`); malformed output raises `ComposerError` and the
  pipeline returns a caveated brief with no findings rather than partial
  salvage. Snapshot refs are resolved in code and merged into `Brief.sources`
  (unresolved ones become caveats). Findings keep the model's order — the
  ranking rubric belongs to the Stats Engine, never the composer.
- Context gating is pinned at the brief seam: the composer receives only
  `place`, `snapshot`, `stats`, and top-K `evidence` for the place key.
- Deferred to PRD §0 known gaps: real LLM client wiring (needs API
  credentials), SQLite FTS5 corpus indexer (Day 6), and the full
  multi-factor ranking rubric (Day 6, with eval).

## Day 5 notes (Verifier + Report Renderer)

- The verifier now enforces the Strong-tier rule: `Strong` requires ≥ 2
  independent evidence streams (distinct datasets), else `rejected`
  (`tests/test_verifier.py`). Ref resolution and confidence-tier checks
  happen in code; entailment remains at the judge boundary.
- `Brief` carries `snapshot_version` and `model_version` (from the manifest)
  so the rendered header can date/version itself; the pipeline populates
  both.
- `render(brief) -> HTML` (new seam, `tests/test_renderer.py`): header
  (ZIP + borough CD + snapshot date + versions), summary, deterministic
  snapshot table, ranked findings with human-readable Socrata row-view
  links, what-changed diff (12m vs previous 12m from stats), caveats, and
  sources. The standing coverage caveat is always appended when missing,
  and all content is HTML-escaped. Markdown variant deferred (PRD §0).

## Pipeline hardening (2026-08-04)

- **Transport:** HTTP statuses >= 400 raise `SocrataHTTPError` (curl now
  reports the status code and headers; the split tolerates `\r\n` or `\n`
  line endings — verified live). 429/5xx and connection failures retry with
  backoff (3 attempts, honoring `Retry-After`, capped at 60 s); non-retryable
  statuses raise immediately. App token reads `SOCRATA_APP_TOKEN` from env.
  All pinned at the gateway seam (`FlakySocrata` boundary double + mocked
  curl parsing).
- **Bound your pulls:** combine `zip` + `since` — full date-window scans of
  311/DOB are slow on the live API; a zip-bounded 311 pull returned 138 rows
  quickly while the unbounded scan timed out. The Day 6 ingestion script must
  always zip-bound.
- **Pagination:** offset pagination + client-side dedupe by row identity
  (:id or full-row signature) + a no-progress guard. True keyset pagination
  was deliberately **not** adopted: it needs server-side `$order`, which
  stalls Socrata on these tables (that is why the gateway avoids it). Overlap
  from dataset mutations is harmless because the writer upserts.
- **Writer (Day 6 prep):** `blockbrief/ingest.py` upserts records by
  (dataset, row_id) into a JSONL snapshot and writes manifests atomically
  (temp file + rename), so re-pulling an inclusive cutoff day is idempotent
  and a failed run never leaves a half-written snapshot.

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
4. **Location Resolver (Day 3 slice):** `place_key(zip, community_district) -> PlaceKey` — format/range validation and spanning-ZIP edge cases, tested against pinned reference geography (a pure public interface, like the gateway).
5. **Evidence Retriever (Day 4 slice):** `retrieve(records, k, topic, dataset, record_type, since) -> rows` — structured filters, topic match, recency ranking, top-K, provenance preserved (a pure public interface).
6. **Report Renderer (Day 5 slice):** `render(brief) -> HTML` — header metadata, human-readable source links on every finding, standing coverage caveat, HTML escaping, deterministic what-changed diff (a pure public interface).

Tests live only at these seams. No module-internal tests, no private-method tests, no database-side assertions.

## Running tests

```bash
python3 -m unittest discover -s tests -t .
```

## Mocking policy

Fixtures at system boundaries only: the Socrata API (fixture snapshot files), the LLM API (`FakeLlm` in `tests/support.py`), and time. Internal modules are never mocked.
