# City Watch — Block Briefs (POC)

A research agent that turns NYC public data into a cited **block diagnosis
brief**: a deterministic snapshot of 311 complaints, DOB permits, and HPD
violations for a ZIP + community district, plus ranked findings that must pass
a truthfulness gate before they appear. The POC's goal is de-risking — proving
the report format and the truthfulness gate are worth building — not the full
product. Full spec: [PRD.md](PRD.md). Domain notes: [CONTEXT.md](CONTEXT.md).

**Status: POC build complete, real-data eval passed.** Days 1–7 built the
system; on 2026-08-05 the eval ran on **real Socrata data** (8 blocks across
Manhattan/Brooklyn/Staten Island, ~395k records ingested) with **DeepSeek
deepseek-chat** (temperature 0, strict JSON) and passed the PRD regression
gate:

| Metric | Target | Measured (real data, DeepSeek, 8 blocks) |
|---|---|---|
| Citation validity | 100% | **100%** (40/40; all source links verified HTTP 200) |
| Claim-support precision (post-verifier) | ≥ 0.90 | **100%** (40/40) |
| Claim-support precision (pre-verifier, informational) | tracked | 100% (40/40) |
| Verifier drop rate | — | 0% this run |
| Coverage guardrail (rich blocks ≥ 3 Moderate+) | 100% | **4/4** |
| Hedge/refusal (thin blocks) | ≥ 90% | **4/4** |
| Fabricated citations | 0 | **0** |
| Cost per report (eval-inclusive) | < $0.10 | **$0.022** |
| Cost per report (production: composer + verifier only) | < $0.10 | **$0.008** |
| Latency per report | < 60 s | **33 s** eval-inclusive · **17 s** production |
| Manual audit sample | 3/3 reviewers pass | checklist generated, human review pending |

Raw results (with per-block findings and caveats) live in `results/`; the
audit checklist in `results/audit_*.md`.

## Quick start

```bash
cp .env.example .env   # then fill in OPENAI_API_KEY (+ SOCRATA_APP_TOKEN for ingestion)
python3 -m unittest discover -s tests -t .     # 117 tests, no network
python3 scripts/eval_cli.py --mode offline     # deterministic eval, no keys needed
python3 scripts/eval_cli.py --mode live        # real LLM numbers (keys in .env)
python3 scripts/audit.py                       # automated audit + human checklist
python3 scripts/audit.py --verify-links        # also HEAD-checks every source URL
```

DeepSeek is the measured default: put `DEEPSEEK_API_KEY=sk-...` in `.env` and
the client auto-uses `deepseek-chat` at `api.deepseek.com`. gpt-4o also passes
the gate at roughly 6× the cost.

## How a brief is built

`generate_brief(place_key, manifest, llm)` runs the whole pipeline:

1. **Data Gateway** pulls Socrata records (311 `erm2-nwe9`, DOB `ipu4-2q9a`,
   HPD `wvxf-dwi5`) with SoQL filters, offset pagination + client-side dedupe,
   status-aware errors, and retry/backoff — always zip-bounded for eval-block
   pulls.
2. **Location Resolver** validates the place key (ZIP + community district),
   handles ZIPs spanning multiple CDs, and scopes records exactly.
3. **Stats Engine** computes deterministic calendar-window aggregates
   (3/6/12 months + previous 12), a monthly trend, and borough-baseline
   expected counts and lift. No LLM ever touches these numbers.
4. **Evidence Retriever / Corpus Indexer** returns top-K rows; the SQLite
   FTS5 corpus (`blockbrief/corpus.py`) is the Day-6 upgrade over in-memory
   token matching. Evidence handed to the composer is scoped to the completed-
   month windows, so partial-month and undated rows can never be cited, and is
   stats-aware: the top labels (across datasets) each contribute rows, so the
   composer can actually cite heat complaints *and* HPD violations instead of
   only the newest (usually parking-dominated) rows.
5. **Brief Composer** makes one LLM call (temperature 0, strict JSON) against
   retrieval-only context, ordered by the deterministic **ranking rubric**
   (recency, lift, stream diversity, severity, citation strength).
6. **Verifier** resolves every citation in code, checks claim numbers
   deterministically against the stats table (the LLM judge once
   rubber-stamped a wrong count — numbers are now verified in code first),
   then runs the entailment judge (cap 8 calls); failures become caveats.
   Strong claims require ≥2 distinct datasets; speculative content never
   reaches findings.
7. **Report Renderer** emits escaped HTML with a snapshot table, ranked
   findings with human-readable Socrata links, the what-changed diff, and the
   standing coverage caveat.

## Eval harness

`eval/golden_set_real.json` defines the real-data golden set — 8 blocks
grounded in live Socrata aggregate counts (documented: Park Slope 11217,
Flatbush 11226, UWS 10025, Hamilton Heights 10031; quiet: Navy Yard 11251,
Tottenville 10307; ambiguous: Midtown South 10001, Lincoln Square 10023).
`blockbrief/eval.py` runs
the pipeline per block, computes the PRD section 14 metrics, stores every run
under `results/`, and applies the regression gate (`citation validity < 100%`,
`claim-support < 0.90`, any fabricated citation, or a coverage-guardrail
failure blocks the run). Offline mode uses pinned per-block responses
(`eval/responses/`) so CI never needs keys.

## Ingestion

```bash
python3 scripts/ingest_eval_blocks.py --block all --since 2026-01-01 \
    --corpus data/corpus.db --fresh
```

Pulls are zip-bounded by design (unbounded date scans of 311/DOB stall on the
live API), records upsert idempotently by (dataset, row_id), and manifests are
written atomically with **real borough baselines** computed server-side via
Socrata aggregation (`$select/$group` — no row transfer; e.g., Brooklyn 311:
1,168,675 records in the eval window) plus coverage stamps. Housing-unit
denominators remain Phase 1 reference data, so lift values are `None` until
then.

## Known gaps (deferred to Phase 1)

- Full ZIP → community-district mapping (resolver validates only the 3 pinned
  ZIPs).
- Housing-unit denominators and true bounding boxes from reference data
  (borough totals are now real via Socrata aggregation; unit-level shares are
  still Phase 1, so lift is `None`).
- Small-cell suppression at tax-block (BBL) granularity.
- Markdown renderer variant.
- DOB permit activity rarely appears in 12-month windows (issuance dates are
  stale), so real briefs are 311+HPD-driven — documented in the manifests.

## File layout

```text
blockbrief/   pipeline, gateway, resolver, stats, retriever, corpus, rank,
              composer, verifier, render, ingest, eval, llm, config
tests/        117 tests at the confirmed seams (no module-internal tests)
fixtures/     snapshot JSONL + manifests + Socrata responses
eval/         golden set + pinned offline responses
scripts/      eval_cli, ingest_eval_blocks, audit
results/      measured eval runs + audit reports
docs/         audit protocol, post-mortem
```

See [docs/postmortem.md](docs/postmortem.md) for what the eval run found and
what changed because of it.

To verify any brief by hand — the five citation checks, reproducing counts,
and the reviewer checklist — see [docs/vetting.md](docs/vetting.md).
