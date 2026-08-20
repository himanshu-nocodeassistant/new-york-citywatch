# City Watch: Block Briefs

City Watch turns NYC public data into a cited block brief. Each brief covers
311 complaints, DOB permits, and HPD violations for a ZIP code and community
district. The system ranks findings and checks their evidence before showing
them.

This is a proof of concept. A real-data evaluation covered 8 NYC blocks and
about 395,000 records.

| Metric | Result |
|---|---|
| Citation validity | **100%** (40/40) |
| Claim-support precision | **100%** (40/40) |
| Cost per report | **$0.008** in production |
| Report latency | **17 seconds** in production |

## Quick start

```bash
cp .env.example .env
python3 -m unittest discover -s tests -t .
python3 scripts/eval_cli.py --mode offline
```

Live runs use the local Codex sign-in, backed by your ChatGPT plan:

```bash
codex login
python3 scripts/eval_cli.py --mode live
```

The live provider defaults to `codex`. API providers remain available by
setting `LLM_PROVIDER=openai` or `LLM_PROVIDER=deepseek` and supplying the
matching API key.

The offline evaluation uses pinned responses and does not need network access
or API keys.

## How it works

The pipeline pulls records from NYC Open Data, resolves the requested ZIP code
and community district, and computes the statistics in code. It retrieves
supporting rows for the leading patterns, asks an LLM to write ranked findings,
then verifies citations and numeric claims before rendering an HTML brief.

## Evaluation

The evaluation harness is in `blockbrief/eval.py`. The real-data cases are in
`eval/golden_set_real.json`; offline cases use the responses in
`eval/responses/`. Run the automated audit with:

```bash
python3 scripts/audit.py
```

Raw evaluation results are in `results/`.

## Ingestion

To fetch evaluation data and build the local corpus:

```bash
python3 scripts/ingest_eval_blocks.py --block all --since 2026-01-01 \
    --corpus data/corpus.db --fresh
```

## Known limitations

- ZIP to community-district support is limited to the pinned evaluation cases.
- Housing-unit denominators and true building boundaries are not included yet.
- DOB data is sparse in the current 12-month windows, so many briefs rely on
  311 and HPD records.

See [docs/postmortem.md](docs/postmortem.md) for evaluation findings and
[docs/vetting.md](docs/vetting.md) for manual citation checks.
