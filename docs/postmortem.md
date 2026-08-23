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
- The original postmortem did not include a signed-off human audit. The later
  approved audit is recorded in `results/audit_2026-08-20T09-50-46.463727+00-00.md`.
- Retrieval ranking uses FTS5 bm25 + recency; the full rubric applies to
  findings, not candidate retrieval (acceptable for the POC, refine in P1).

## Recommendations for Phase 1

- Model: keep gpt-4o pinned; revisit mini-class models only if one passes the
  same gate (the harness makes that cheap to test).
- Reference data: real ZIP→CD mapping, housing units, and borough baselines
  with provenance; the writer and resolver are ready for them.
- Automation: wire the offline eval into CI so every PR runs the gate.
- Eval set: expand to 40+ real blocks once live ingestion is routine.

## Addendum — real-data eval (2026-08-05)

After the fixture-based POC, the full pipeline ran against **real Socrata
data**: 8 blocks across Manhattan/Brooklyn/Staten Island (~395k records
ingested zip-bounded), real borough baselines via server-side aggregation, and
the eval **passed the regression gate with DeepSeek deepseek-chat** — citation
validity 100% (31/31), post-verifier claim support 100%, coverage 4/4, hedge
4/4, 0 fabricated citations, $0.008/report production, 18 s/report.

What the real-data run found (all fixed test-first):

1. **The LLM judge rubber-stamped wrong counts.** gpt-4o/DeepSeek wrote
   claims like "8,449 Class B violations" when the stats say 7,741, and the
   judge approved them. The verifier now checks every claim number against the
   stats table deterministically (before the judge); counts below 100 and
   years/ZIP codes are excluded as non-counts.
2. **Recency-only retrieval starved the composer.** The newest rows in real
   data are parking-dominated; findings about heat or violations had no
   citable evidence. Retrieval is now stats-aware: the top 12-month labels
   each contribute rows across datasets.
3. **Generic 311 descriptors broke snippet verification.** Rows with
   description "Other"/"N/A" failed `snippet in description`; a snippet
   matching the row's label now resolves (the label is part of the source).
4. **Quiet blocks over-produced findings.** A 16-record block got 8 findings;
   golden-set `max_findings` is now enforced at generation.
5. **Contexts were too big for rate limits.** Full borough baselines (182
   labels) blew the token budget; the LLM context is now condensed to the top
   20 labels (12× smaller) with `top_facts` giving the composer verbatim exact
   counts.
6. **Model choice measured, not assumed.** gpt-4o-mini failed the tier
   discipline; gpt-4o passed at ~$0.03/report; DeepSeek `deepseek-chat` passes
   at $0.008/report with 100% post-verifier precision and is now the measured
   default config.

Remaining honest gaps: housing-unit denominators (lift stays `None` until
Phase 1 reference data), DOB permit activity rarely lands in 12-month windows
(issuance dates are stale), the human audit checklist is generated but not
reviewed, and no advocate/journalist reaction has been captured yet.

## Addendum — offset-pagination bug found by manual vetting (2026-08-10)

A reviewer clicking an HPD citation asked why the row didn't mention the
neighborhood, and was told to check the row's ZIP/board fields. Reproducing
the finding's count (`CLASS A VIOLATION ... 436 records`) against Socrata
returned **646** — a 210-row gap. Root cause: the gateway paginated with
`$offset` but **no `$order`**; Socrata's default ordering shifts between
requests, pages overlap (verified: page 1 shared 345 rows with page 0), and
the client-side dedupe guard silently dropped the overlap and stopped early.
The fix was stable `$order` per dataset (for example, `approveddate,
violationid`). It returned exactly `count(*)` for HPD ZIP 11217: 3,422 =
3,422. The snapshots were then re-ingested, the eval was rerun, and the
briefs were rendered again. The old recorded counts were understated.

## Current status (2026-08-23)

All 8 evaluation snapshots are refreshed. The full eval passed with 100%
citation validity and 100% post-verifier claim support. I reviewed the sampled
citations for all 8 blocks. The remaining limits are housing-unit denominators,
stale DOB issuance dates, and the scope labels for ZIP-wide versus ZIP plus
community-district counts.
