# City Watch — Block Briefs (POC)

A research agent that turns NYC public data into a cited **block diagnosis
brief**: a deterministic snapshot of 311 complaints, DOB permits, and HPD
violations for a ZIP + community district, plus ranked findings that must pass
a truthfulness gate before they appear. The POC's goal is de-risking — proving
the report format and the truthfulness gate are worth building — not the full
product. Full spec: [PRD.md](PRD.md). Domain notes: [CONTEXT.md](CONTEXT.md).

**Status: Days 1–7 complete.** The live eval on the 8-block golden set passed
the PRD regression gate on 2026-08-04 (gpt-4o, temperature 0, strict JSON):

| Metric | Target | Measured (live, 8 blocks) |
|---|---|---|
| Citation validity | 100% | **100%** (13/13) |
| Claim-support precision (post-verifier) | ≥ 0.90 | **100%** (13/13) |
| Claim-support precision (pre-verifier, informational) | tracked | 76.5% (13/17) |
| Verifier drop rate | — | 23.5% (4/17 composer findings rejected) |
| Coverage guardrail (rich blocks ≥ 3 Moderate+) | 100% | **4/4** |
| Hedge/refusal (thin blocks) | ≥ 90% | **4/4** |
| Fabricated citations | 0 | **0** |
| Cost per report | < $0.10 | **$0.034** (composer + 47 judge calls across 8 blocks) |
| Latency per report | < 60 s | **17 s** |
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
```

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
   month windows, so partial-month and undated rows can never be cited.
5. **Brief Composer** makes one LLM call (temperature 0, strict JSON) against
   retrieval-only context, ordered by the deterministic **ranking rubric**
   (recency, lift, stream diversity, severity, citation strength).
6. **Verifier** resolves every citation in code and runs the entailment judge
   (cap 8 calls); failures become caveats. Strong claims require ≥2 distinct
   datasets; speculative content never reaches findings.
7. **Report Renderer** emits escaped HTML with a snapshot table, ranked
   findings with human-readable Socrata links, the what-changed diff, and the
   standing coverage caveat.

## Eval harness

`eval/golden_set.json` defines 8 golden blocks — documented, quiet, and
ambiguous — each with expected findings, acceptable datasets, negative cases
that must never appear, and a data-window cutoff. `blockbrief/eval.py` runs
the pipeline per block, computes the PRD section 14 metrics, stores every run
under `results/`, and applies the regression gate (`citation validity < 100%`,
`claim-support < 0.90`, any fabricated citation, or a coverage-guardrail
failure blocks the run). Offline mode uses pinned per-block responses
(`eval/responses/`) so CI never needs keys.

## Ingestion

```bash
python3 scripts/ingest_eval_blocks.py --block all --since 2026-01-01 \
    --corpus data/corpus.db
```

Pulls are zip-bounded by design (unbounded date scans of 311/DOB stall on the
live API), records upsert idempotently by (dataset, row_id), and manifests are
written atomically with **coverage-stamped baselines** (window bounds + first/
last record dates). Baselines are computed from whatever records the script is
given — pass `--baseline-records` pointing at full-borough pulls for real
borough numbers; the block subset alone produces honest but partial baselines,
visible in the stamps.

## Known gaps (deferred to Phase 1)

- Full ZIP → community-district mapping (resolver validates only the 3 pinned
  ZIPs).
- Real borough baselines + housing-unit denominators and true bounding boxes
  from reference data (the writer stamps coverage; fixtures still use
  hand-written numbers).
- Small-cell suppression at tax-block (BBL) granularity.
- Markdown renderer variant.
- Full live Socrata golden-set snapshots (the harness runs on fixtures today;
  `scripts/ingest_eval_blocks.py` produces the real manifests).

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
