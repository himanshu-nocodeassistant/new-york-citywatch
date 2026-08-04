# POC Post-mortem — Days 6–7 (2026-08-04)

## What was planned

Day 6: eval harness (8–10 golden blocks, metric scripts, regression gate), the
eval-block ingestion script with coverage-stamped baselines, the SQLite FTS5
corpus indexer, the full ranking rubric, and real LLM client wiring. Day 7:
manual audit, README with measured numbers, written post-mortem, exit-criteria
table.

## What was delivered

- **Eval harness** (`blockbrief/eval.py`, `eval/golden_set.json`): 8 golden
  blocks across documented / quiet / ambiguous categories, metric computation
  for every PRD section 14 definition, results storage under `results/`, and a
  regression gate that blocks on citation validity < 100%, post-verifier claim
  support < 0.90, any fabricated citation, coverage-guardrail failure, plus
  negative-case and dataset-scope violations.
- **Offline + live modes** (`scripts/eval_cli.py`): deterministic pinned
  responses for CI, or the real LLM client (temperature 0, strict JSON,
  composer + judge with an 8-call cap).
- **Corpus indexer** (`blockbrief/corpus.py`): SQLite FTS5 full-text search
  with structured filters, returning the same canonical records as the
  retriever; wired into the pipeline as an optional retrieval backend.
- **Ranking rubric** (`blockbrief/rank.py`): deterministic multi-factor scores
  (recency, relative lift, stream diversity, severity, citation strength);
  findings are re-ranked and capped at 8 before any judge call.
- **Ingestion script** (`scripts/ingest_eval_blocks.py`): zip-bounded pulls,
  idempotent upsert, atomic manifests with coverage-stamped baselines and
  bbox, optional corpus build. Smoke-tested live: 4,059 311 + 28,640 DOB +
  342 HPD rows for one block.
- **LLM client** (`blockbrief/llm.py`): OpenAI-compatible chat completions
  with usage/cost accounting; keys from `.env`.
- **Audit protocol** (`scripts/audit.py`, `docs/audit.md`): automated checks
  (link shape, row existence, snippet match) + deterministic ≥20% human-audit
  checklist.
- **Tests**: 44 new tests at the new seams (config, LLM client, corpus, rank,
  eval, baseline writer). Total suite: 117 tests, all green.

## Measured numbers (live eval, 2026-08-04)

8 blocks · gpt-4o · temperature 0 · strict JSON:

| Metric | Result |
|---|---|
| Citation validity | 100% (13/13) |
| Claim support, pre-verifier | 76.5% (13/17) |
| Claim support, post-verifier | 100% (13/13) |
| Verifier drop rate | 23.5% (4 of 17 composer findings rejected) |
| Coverage | 4/4 rich blocks |
| Hedge/refusal | 4/4 thin blocks |
| Fabricated citations | 0 |
| Negative-case violations | 0 |
| Cost | $0.27 total ≈ **$0.034/report** (includes eval's extra precision judges) |
| Latency | 135 s total ≈ **17 s/report** |

Both cost and latency pass the POC exit targets with a wide margin.

## What the eval run actually found (and what changed)

1. **The mini-class model fails the tier discipline.** With
   `gpt-4o-mini`, findings were labeled Strong while citing multiple rows from
   the same dataset (one evidence stream), and claims sometimes contradicted
   the stats. The verifier correctly rejected them, but coverage failed. The
   prompt was hardened with an explicit wrong/right confidence example and the
   default model was pinned to `gpt-4o` (measured decision; README documents
   the cost trade-off). This is exactly the failure mode the verifier exists
   to catch — the gate worked as designed.
2. **Snippet-only entailment cannot judge stats-backed claims.** Findings
   legitimately reference deterministic numbers ("five complaints in six
   months", "lift of 10.0"). The judge was scoring them absent because the
   numbers aren't in the snippets. The judge now receives the block snapshot
   and checks numeric claims against the stats (guardrail 2: numbers come from
   SQL). Post-verifier precision went from 0% → 100% on the rich block.
3. **Evidence leaked outside the stats window.** The edge block's composer was
   handed rows with missing dates and rows in the partial snapshot month, and
   wrote findings about them — exactly the golden negative cases. The pipeline
   now scopes composer evidence to the completed-month windows, so undated and
   partial-month rows stay in totals but can never be cited. Negative-case
   violations: 2 → 0.
4. **Post-verifier precision was mis-measured.** Counting dropped findings in
   the denominator punished the verifier for catching bad findings (78.9%
   while doing its job). Post-verifier precision now re-judges the kept output
   independently (100%), and the drop rate is tracked separately (23.5%) as
   the honest signal of how much the verifier filters.
5. **Hedge phrasing is model-specific.** The thin-block caveats used "solely
   on 311 data", "low number of records", "may not accurately reflect" — the
   rubric now recognizes real hedging language. Hedge/refusal: 2/4 → 4/4.

## Known limitations (honest)

- The golden set's manifests are fixtures; real-block snapshots need a live
  ingestion run, and the harness's "documented" grounding notes point at the
  authoritative sources the fixtures stand in for.
- Borough baselines in fixtures are hand-written; the writer stamps coverage
  but full-borough totals need Phase 1 reference data.
- The human-audit checklist is generated but not yet signed off by reviewers.
- Retrieval ranking uses FTS5 bm25 + recency; the full rubric applies to
  findings, not candidate retrieval (acceptable for the POC, refine in P1).

## Recommendations for Phase 1

- Model: keep gpt-4o pinned; revisit mini-class models only if one passes the
  same gate (the harness makes that cheap to test).
- Reference data: real ZIP→CD mapping, housing units, and borough baselines
  with provenance; the writer and resolver are ready for them.
- Automation: wire the offline eval into CI so every PR runs the gate.
- Eval set: expand to 40+ real blocks once live ingestion is routine.
