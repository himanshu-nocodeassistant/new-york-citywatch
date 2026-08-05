# City Watch — Block Briefs (POC)

A research agent that turns NYC public data into a cited **block diagnosis brief**. This week's goal is de-risking: prove the report format and the truthfulness gate are worth building, not the full product.

See [PRD.md](PRD.md) for the full spec (Draft v3).

## Current status (2026-08-04)

**Days 1–7 complete + real-data eval — 144/144 tests green.** Real Socrata
ingestion lives behind the Data Gateway (311 `erm2-nwe9`, DOB `ipu4-2q9a`,
HPD `wvxf-dwi5`); the **Location Resolver** validates place keys and handles
spanning ZIPs; the **Stats Engine** computes calendar-window aggregates, a
monthly trend, and borough-baseline counts/lift; the **Evidence Retriever** is
now stats-aware (top labels across datasets each contribute rows); the **Brief
Composer** enforces strict JSON with exact `top_facts` counts; the **Verifier**
checks claim numbers deterministically against stats before the entailment
judge; the **Report Renderer** emits escaped HTML; and the **eval harness**
runs an 8-block golden set with a regression gate in offline/live modes. The
**real-data eval passed the gate on 2026-08-05** (DeepSeek deepseek-chat, 8
blocks, ~395k ingested records): citation validity 100% (40/40, links verified
HTTP 200), post-verifier claim support 100%, coverage 4/4, hedge 4/4, 0
fabricated citations, $0.008/report production, 17 s/report. See [README.md](README.md),
[docs/postmortem.md](docs/postmortem.md), and `results/`.

## Real-data eval notes (2026-08-05)

- **Data:** `data/eval_blocks/` holds zip-bounded snapshots for 8 real blocks
  (gitignored; ~395k records). Borough baselines are real — computed
  server-side via `gateway.fetch_aggregate` (`$select/$group`; Brooklyn 311:
  1,168,675 in the 12-month window) — and coverage-stamped. Housing-unit
  denominators are `None` (Phase 1), so `expected`/`lift` are `None`.
- **Golden set:** `eval/golden_set_real.json` — blocks grounded in the actual
  counts (documented: 11217/BK06, 11226/BK14, 10025/MN07, 10031/MN09; quiet:
  11251/BK02, 10307/SI03; ambiguous: 10001/MN04, 10023/MN07). Categories were
  adjusted to the data (e.g., midtown-south is ambiguous, not documented).
- **Fixes the real run forced:** (1) the LLM judge rubber-stamped wrong counts
  ("8,449 Class B" vs stats 7,741) — the verifier now checks every claim
  number against the stats deterministically before the judge; (2) recency-only
  evidence was parking-dominated — retrieval is stats-aware; (3) 311
  descriptors like "Other"/"N/A" broke snippet matching — a snippet matching
  the row's label now resolves; (4) quiet blocks over-produced findings —
  golden `max_findings` is enforced at generation; (5) ZIP codes in claims
  ("ZIP 10025") were misread as counts — now skipped.
- **Models:** DeepSeek `deepseek-chat` (via `DEEPSEEK_API_KEY` in `.env`)
  passes the gate at $0.008/report production; gpt-4o passes at ~6× the cost.
- **Benchmarks:** manifests carry per-ZIP benchmarks (rank among borough ZIPs
  + borough share per label, from server-side aggregates); the renderer shows
  them in the snapshot table so end users get high/low context without
  housing-unit shares.
- **Links:** row permalinks were wrong (`/d/{id}/1/{row}` 404s); correct forms
  are `…/d/erm2-nwe9/{unique_key}`, `…/d/ipu4-2q9a/{job}`, `…/d/wvxf-dwi5/
  {violationid}`. `scripts/audit.py --verify-links` HEAD-checks every source
  URL. A data-rich block with empty composer output is retried once.

## Day 6 notes (Eval harness + live wiring)

- `generate_brief(place_key, manifest, llm, corpus_path=None, max_findings=8)`
  builds context through `build_context(...)`, composes, ranks findings by the
  deterministic rubric, then verifies (judge cap 8). Composer evidence is
  **window-scoped**: rows with missing dates or dates in the partial snapshot
  month stay in stats totals but are never handed to the composer, so they
  cannot be cited (guardrail 10).
- The **entailment judge receives the block snapshot** (`stats` in the judge
  payload): numeric claims are checked against deterministic stats, not just
  snippets — a claim like "five complaints in six months" is supported only
  when the stats agree.
- Confidence tiers are enforced structurally: Strong requires ≥ 2 *distinct
  datasets* in one finding's evidence_refs; two rows from one dataset is
  Moderate at most. The prompt carries a worked example; the verifier remains
  the enforcement point (mini-class models over-label — measured, hence the
  `gpt-4o` default in `blockbrief/llm.py`).
- Eval metrics follow PRD §14 exactly: citation validity, pre/post claim
  support (post = independent re-judge of kept findings), verifier drop rate
  (informational), coverage, hedge/refusal, fabricated citations, negative
  cases, dataset scope, cost/latency. `regression_gate` blocks on citation
  validity < 100%, post support < 0.90, any fabricated citation, coverage
  failure, negative-case or dataset-scope violations, or missing expected
  findings.
- `scripts/ingest_eval_blocks.py` always zip-bounds pulls; records upsert by
  (dataset, row_id); manifests are atomic with **coverage-stamped baselines**
  (window bounds + first/last record dates). Smoke-tested live: 4,059 311 +
  28,640 DOB + 342 HPD rows for ZIP 11217.

## Day 7 notes (audit + wrap)

- `scripts/audit.py` automates the PRD manual-audit checks (link shape, row
  existence, snippet match) and emits a deterministic ≥ 20% human checklist
  per block (`results/audit_*.md`); the 5-step protocol is in
  `docs/audit.md`.
- Measured numbers, the exit-criteria table, and the written post-mortem live
  in [README.md](README.md) and [docs/postmortem.md](docs/postmortem.md);
  PRD §0 and §6 carry the same numbers.
- Human-only remaining item: 3/3 reviewer sign-off on the audit sample.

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
7. **Eval harness (Day 6 slice):** `run_eval(llm, golden_set) -> report` + `regression_gate(metrics)` — golden-block metrics (citation validity, claim support pre/post, coverage, hedge, fabricated citations, negative cases), gate thresholds, results storage (a pure public interface; offline mode is deterministic).
8. **Corpus indexer (Day 6 slice):** `build_corpus(db, records)` + `search(db, topic, ...) -> rows` — SQLite FTS5 full-text + structured filters returning canonical records (a pure public interface).
9. **Ranking rubric (Day 6 slice):** `rank_findings(findings, stats, records, k) -> findings` + `label_rank_scores(stats)` — deterministic multi-factor ordering, no LLM (a pure public interface).
10. **LLM client (Day 6 slice):** `OpenAILlm.compose_brief/judge_entailment` — temperature 0, strict JSON, usage/cost accounting, tested against a fake transport at the HTTP boundary.
11. **Config (Day 6 slice):** `load_env` / `require_env` — dependency-free `.env` loading, existing env wins.

Tests live only at these seams. No module-internal tests, no private-method tests, no database-side assertions.

## Running tests

```bash
python3 -m unittest discover -s tests -t .
```

## Mocking policy

Fixtures at system boundaries only: the Socrata API (fixture snapshot files), the LLM API (`FakeLlm` in `tests/support.py`), and time. Internal modules are never mocked.
