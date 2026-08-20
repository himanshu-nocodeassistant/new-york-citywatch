# City Watch: Block Briefs

City Watch turns NYC public data into a cited block brief. Each brief covers
311 complaints, DOB permits, and HPD violations for a ZIP code and community
district. The system ranks findings and checks their evidence before showing
them.

This is a proof of concept. The real-data evaluation ran on 8 blocks across
Manhattan, Brooklyn, and Staten Island. It ingested about 395,000 records and
used DeepSeek with strict JSON output.

| Metric | Target | Measured (real data, DeepSeek, 8 blocks) |
|---|---|---|
| Citation validity | 100% | **100%** (40/40; all source links verified HTTP 200) |
| Claim-support precision (post-verifier) | ≥ 0.90 | **100%** (40/40) |
| Claim-support precision (pre-verifier, informational) | tracked | 100% (40/40) |
| Verifier drop rate | tracked | 0% this run |
| Coverage guardrail (rich blocks ≥ 3 Moderate+) | 100% | **4/4** |
| Hedge/refusal (thin blocks) | ≥ 90% | **4/4** |
| Fabricated citations | 0 | **0** |
| Cost per report (eval-inclusive) | < $0.10 | **$0.022** |
| Cost per report (production: composer + verifier only) | < $0.10 | **$0.008** |
| Latency per report | < 60 s | **33 s** including eval · **17 s** in production |
| Manual audit sample | 3/3 reviewers pass | checklist generated, human review pending |

Raw results and per-block findings are in `results/`. The audit checklist is in
`results/audit_*.md`.

## Quick start

```bash
cp .env.example .env   # fill in keys before live runs
python3 -m unittest discover -s tests -t .     # 160 tests, no network
python3 scripts/eval_cli.py --mode offline     # deterministic eval, no keys needed
python3 scripts/eval_cli.py --mode live        # real LLM numbers (keys in .env)
python3 scripts/audit.py                       # automated audit + human checklist
python3 scripts/audit.py --verify-links        # also HEAD-checks every source URL
```

DeepSeek is the measured default. Put `DEEPSEEK_API_KEY=sk-...` in `.env` and
the client uses `deepseek-chat` at `api.deepseek.com`. You can also use any
OpenAI-compatible endpoint.

## How a brief is built

`generate_brief(place_key, manifest, llm)` runs the whole pipeline:

1. **Data Gateway** pulls Socrata records (311 `erm2-nwe9`, DOB `ipu4-2q9a`,
   HPD `wvxf-dwi5`) with SoQL filters, pagination, deduplication, retries, and
   ZIP-bounded eval pulls.
2. **Location Resolver** validates the place key (ZIP + community district),
   handles ZIPs spanning multiple CDs, and scopes records exactly.
3. **Stats Engine** computes deterministic calendar-window aggregates
   (3, 6, and 12 months plus the previous 12), a monthly trend, and borough
   baselines. The LLM does not calculate these numbers.
4. **Evidence Retriever / Corpus Indexer** returns top-K rows; the SQLite
   FTS5 corpus (`blockbrief/corpus.py`) indexes the evidence. The composer only
   sees completed-month data, and retrieval includes the leading labels across
   datasets instead of returning mostly recent parking records.
5. **Brief Composer** makes one LLM call (temperature 0, strict JSON) against
   retrieval-only context, ordered by recency, lift, stream diversity, severity,
   and citation strength.
6. **Verifier** resolves every citation in code, checks claim numbers
   deterministically against the stats table, then runs an entailment judge with
   a limit of 8 calls. Failed checks become caveats.
   Strong claims require ≥2 distinct datasets; speculative content never
   reaches findings.
7. **Report Renderer** emits escaped HTML with a snapshot table, ranked
   findings with human-readable Socrata links, the what-changed diff, and the
   standing coverage caveat.

## Eval harness

`eval/golden_set_real.json` defines the real-data golden set for 8 blocks
grounded in live Socrata aggregate counts (documented: Park Slope 11217,
Flatbush 11226, UWS 10025, Hamilton Heights 10031; quiet: Navy Yard 11251,
Tottenville 10307; ambiguous: Midtown South 10001, Lincoln Square 10023).
`blockbrief/eval.py` runs the pipeline per block, computes the evaluation
metrics, stores every run under `results/`, and applies the regression gate.
The gate blocks runs with invalid citations, claim support below 0.90,
fabricated citations, or a coverage failure. Offline mode uses pinned responses
(`eval/responses/`) so CI never needs keys.

## Ingestion

```bash
python3 scripts/ingest_eval_blocks.py --block all --since 2026-01-01 \
    --corpus data/corpus.db --fresh
```

Pulls are ZIP-bounded because broad 311 and DOB date scans can stall on the
live API. Records are upserted by `(dataset, row_id)`. Manifests are written
atomically, with real borough baselines computed by Socrata aggregation and
coverage stamps. Housing-unit denominators are not included yet, so lift
values remain `None`.

## Known gaps

- Full ZIP to community-district mapping. The resolver currently validates the
  3 pinned ZIPs.
- Housing-unit denominators and true bounding boxes from reference data.
- Small-cell suppression at tax-block (BBL) granularity.
- Markdown renderer variant.
- DOB permit activity rarely appears in 12-month windows because issuance
  dates are stale. Real briefs are therefore driven mostly by 311 and HPD data.

## File layout

```text
blockbrief/   pipeline, gateway, resolver, stats, retriever, corpus, rank,
              composer, verifier, render, ingest, eval, llm, config
tests/        160 tests at the confirmed seams (no module-internal tests)
fixtures/     snapshot JSONL + manifests + Socrata responses
eval/         golden set + pinned offline responses
scripts/      eval_cli, ingest_eval_blocks, audit
results/      measured eval runs + audit reports
docs/         audit protocol, post-mortem
```

See [docs/postmortem.md](docs/postmortem.md) for the evaluation findings.

To verify a brief by hand, including citation checks and count reproduction,
see [docs/vetting.md](docs/vetting.md).
