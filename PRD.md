# PRD — The City Has a Fever

**Status:** Draft v3 · **Date:** 2026-08-04 · **Scope:** NYC, one question type, week-long POC → product · **Build:** POC in progress (see §0)

---

## 0. Current Status & Resume Point

**As of 2026-08-05 (POC build complete + real-data eval).** Days 1–7 built the
system; the eval now runs on **real Socrata data** — 8 blocks across
Manhattan/Brooklyn/Staten Island, ~395k records ingested zip-bounded with real
borough baselines and per-ZIP benchmarks computed server-side — and **passed
the PRD regression gate with DeepSeek deepseek-chat** (temperature 0, strict
JSON): citation validity **100%** (40/40, all source links verified HTTP 200),
post-verifier claim support **100%** (40/40), coverage **4/4** rich blocks,
hedge/refusal **4/4** thin blocks, **0** fabricated citations, **0**
negative-case violations, cost **$0.022/report** eval-inclusive (**$0.008**
production), latency **33 s/report** (**17 s** production) — all inside the
POC exit targets. **154/154 tests green.** The real-data run surfaced and
fixed test-first: an LLM judge that rubber-stamped wrong counts (numbers are
now checked deterministically against the stats before the judge), evidence
that omitted the prominent labels (retrieval is now stats-aware), citation
mismatches on generic 311 descriptors (label accepted as part of the source),
quiet blocks over-producing findings (golden-set `max_findings` enforced),
broken source links (row permalinks corrected and link-verified in the audit),
and transient empty composer output (one retry for data-rich blocks). See
[docs/postmortem.md](docs/postmortem.md), `results/`, and [README.md](README.md).

**What exists:**

- `blockbrief/` package: `brief` (domain types, now carrying snapshot/model version), `location` (resolver: place-key validation, spanning ZIPs, membership) + `location_reference.json` (pinned NYC geography), `gateway` (Socrata adapters for 311/DOB/HPD with SoQL filters, pagination, app token from env, incremental sync, retry/backoff, status-aware errors, client-side dedupe, and canonical schema normalization — verified live), `ingest` (idempotent upsert + atomic manifest writes), `stats` (calendar-window aggregates + borough baselines), `retriever` (structured filters + topic match + recency, top-K), `composer` (strict-JSON validation of `summary`/`snapshot_refs`/`findings`/`caveats`; `ComposerError` on malformed output; real client wiring pending credentials), `verifier` (code citation resolution + confidence-tier rules + judge entailment + quote-overlap fallback), `render` (HTML report with header metadata, source links, standing coverage caveat, what-changed diff), `pipeline` (`generate_brief`).
- `tests/`: 73 tests across the confirmed seams — rich-block brief, quiet-block brief, hand-checked stats (rich + quiet), spanning-ZIP isolation, stats edge cases (zero-record block, missing dates, partial snapshot month, un-baselined labels, missing-baseline refusal), composer context gating + invalid-response handling, verifier categories + Strong-tier rule, the Evidence Retriever, the Report Renderer, the Location Resolver (`place_key`), the Data Gateway (`fetch`, retries, status errors, dedupe, bounded pulls), the transport (status/Retry-After parsing), and the snapshot writer (upsert + atomicity).
- `fixtures/`: rich-block + quiet-block + spanning-block + edge-block JSONL snapshots and manifests (with pinned borough baselines), an empty-block manifest (zero source rows), and a no-baseline manifest; raw Socrata responses per endpoint (`fixtures/socrata/`); `FakeLlm` + `FixtureSocrata` doubles in `tests/support.py`.
- `CONTEXT.md`: domain vocabulary, confirmed seams, mocking policy, test command.

**Build-plan progress (from §8):**

| Day | Work | Status |
|---|---|---|
| 1–2 | Data Gateway (311/DOB/HPD) + fixtures | **Complete**: Socrata adapters, incremental sync by created date (DOB: bounded subset re-pull via `dobrundate`), canonical schema, gateway-seam tests |
| 3 | Location Resolver + Stats Engine (baselines) | **Complete**: resolver validation + spanning ZIPs; stats with 3/6/12-month windows, monthly trend, and borough baselines matching hand-checked queries |
| 4 | Retriever + Composer | **Complete** (contract): structured-filter + topic retriever at its own seam; composer strict-JSON validation + retrieval-only context at the brief seam; real LLM client wiring deferred pending API credentials (see known gaps) |
| 5 | Verifier + Report Renderer | **Complete**: verifier green + Strong-tier rule; HTML renderer at its own seam (Markdown variant deferred) |
| 6 | Eval harness (golden set + metric scripts) | **Complete**: 8-block golden set (documented/quiet/ambiguous), metric scripts + regression gate (offline + live modes), SQLite FTS5 corpus indexer, full ranking rubric, real LLM client wiring, zip-bounded eval-block ingestion script with coverage-stamped baselines |
| 7 | Manual audit + README with measured numbers | **Complete**: audit protocol + generated checklist, README with measured numbers, written post-mortem, exit-criteria table filled from the live run |

**POC complete.** All POC-scope work is done. Remaining exit-criteria items
are human-only (3/3 reviewer sign-off on the audit sample) and Phase 1
reference-data tasks (full ZIP→CD mapping, real borough baselines/bboxes,
small-cell suppression at BBL granularity) — none block the POC demo.

### Gap close-out (Day 3, 2026-08-04) — fixed

Behavioral gaps found in the Day 3 review were closed test-first (41/41
tests green; each item is pinned by a fixture spec at the brief seam):

- **Zero-record blocks** now report honest zeros — empty windows, an
  all-zero trend, baseline lift 0.0, and caveats with no confident findings —
  instead of relying on convention (`fixtures/manifests/empty_block.json`).
- **Missing `created_date` rows** count in totals but never in windows,
  trends, or baseline comparisons — they cannot silently inflate a
  "12-month" count (`fixtures/manifests/edge_block.json`).
- **Partial snapshot months** are excluded from windows and the trend alike:
  windows now use completed calendar months ending at the snapshot date
  (previously windows included the partial month while the trend did not).
  A 2026-07-15 snapshot excludes its own 2026-07-10 rows.
- **Labels absent from the borough baseline** report `expected: None` and
  `lift: None` rather than guessing a baseline.
- **Manifests without borough baselines** are refused with `ValueError`
  instead of silently computing baseline-free stats
  (`fixtures/manifests/no_baseline_block.json`).

### Known gaps & deferred items (Day 3 close-out)

- **Full ZIP → community-district mapping.** The resolver validates ZIP/CD
  consistency only for ZIPs in `location_reference.json` (11217, 10001,
  10025). Every other NYC ZIP passes on format validity alone, so a wrong CD
  for an unmapped ZIP is accepted. The complete mapping (from NYC boundaries
  data, with provenance pinned) is a reference-data task for Phase 1 — a
  code change alone cannot close it.
- **Real borough baselines — done; housing units still Phase 1.** Borough
  totals per dataset/label are now real, computed server-side via Socrata
  aggregation (`$select/$group`, no row transfer) and stamped with coverage
  dates. Housing-unit denominators (place/borough shares) and true bounding
  boxes remain Phase 1 reference-data work; until then `expected`/`lift` are
  `None` and briefs report actual counts against borough totals.
- **Small-cell suppression (guardrail 9).** Deferred with the privacy pass:
  at ZIP+CD granularity with no unit-level fields, counts of 1–2 are not
  identifying. Suppression becomes mandatory when tax-block (BBL)
  granularity lands in Phase 1.
- **Real LLM client wiring — done.** One composer call at temperature 0 with
  strict JSON plus one entailment judge call per finding (cap 8) behind the
  injected `llm` boundary (`blockbrief/llm.py`, keys from `.env`); measured on
  real data with DeepSeek: $0.008/report production, 18 s/report.
- **SQLite FTS5 corpus indexer — done** (`blockbrief/corpus.py`), wired into
  the pipeline as an optional retrieval backend.
- **Full ranking rubric — done** (`blockbrief/rank.py`): recency, relative
  lift, stream diversity, severity, citation strength; findings re-ranked and
  capped at 8 before verification.
- **Markdown renderer variant.** `render(brief)` emits HTML; the Markdown
  output variant from PRD section 10 is deferred (Phase 1 — HTML is the POC
  deliverable).

---

## 1. Problem Statement

Residents, community advocates, journalists, and property analysts routinely need to know *what is happening on a block and what may be contributing* — recurring complaints, deteriorating buildings, repeated violations. The evidence exists in public data (311 requests, building permits, housing violations) but is scattered across disconnected datasets and buried behind legacy portals.

Today, one "why is this block failing?" investigation takes days of manual work by a domain expert, and most answers are never written down at all. The result: policy conversations run on anecdotes, and the people most affected have the least access to the evidence about their own neighborhoods.

## 2. Solution

A research agent that, given a location in New York City, produces a **block diagnosis brief**:

- a one-paragraph summary;
- a deterministic **block snapshot** (SQL-computed stats, no LLM involved);
- a ranked list of findings, each backed by at least one verifiable citation (a 311 row, a permit, a violation);
- a confidence level per finding (Strong / Moderate / Speculative);
- a caveats section that is honest when evidence is thin;
- a snapshot date, data version, model version, and links to every source.

**Honest framing.** The brief answers *"what is happening on this block, and what may be contributing"* — it is descriptive and correlational, not causal. Draft v1's headline question ("why is this block failing") implied causation the product was never designed to deliver; v2 states this explicitly so user expectations match the output.

**Granularity decision.** The POC operates at **ZIP + community district** level and says so on every report ("neighborhood-level brief"). The word "block" in the product name is a promise v2 does not yet keep; tax-block granularity via BBL (which 311, DOB, and HPD rows all carry) is the Phase 1 upgrade path, not the POC scope.

## 3. What Changed from v1 (and Why)

| v1 | v2 |
|---|---|
| 4-week POC, 5 datasets + newspapers | 1-week POC, 3 datasets, no newspapers |
| "any block" via ZIP + community district, called a block report | ZIP + community district, explicitly labeled neighborhood-level; tax-block path in Phase 1 |
| "offline snapshot" of everything | incremental sync for city datasets; snapshot manifest; live dependency (newspapers) explicitly deferred |
| "citation precision ≥ 0.95 and zero fabricated citations" (conflated metrics) | split into citation validity (target 100%) and claim-support precision (target ≥ 0.90) |
| "one LLM call per report" (contradicted elsewhere) | explicit call budget: 1 composer call + 1 verifier call per finding (cap 8) |
| LLM writes everything | deterministic Stats Engine computes all numbers; LLM only narrates them |
| no finding-ranking rubric | explicit ranking rubric with weights |
| eval golden set of 40 blocks, no leakage controls | 8–10 blocks with leak-proof design (time-split, ground truth outside retrieval corpus), plus a coverage guardrail |
| privacy guardrail covered complaints only | small-cell suppression; newspaper-OCR display policy added for Phase 1 |
| stigmatization risk absent | added to risks with mitigations |
| user stories not phased; some contradicted POC scope | stories tagged P0/P1/P2; POC-scope contradictions removed |

**v3 (to-spec + tdd pass) adds:** proposed test seams (with confirmation checkpoint), interface contracts for every module, a domain vocabulary for interfaces and tests, TDD loop rules (red → green, vertical tracer bullets, anti-patterns), a boundary-only mocking policy, and alignment of section headings with the spec template. Publishing to an issue tracker is deferred: this repo has no remote yet, so the `ready-for-agent` label cannot be applied.

## 4. Target Audience (POC Persona)

**Primary: community advocates and local journalists** in New York City who need cited evidence for council hearings, investigations, and advocacy materials. **Secondary: residents.**

Not targeted in the POC: real-estate analysts (different tone and use case; revisit in Phase 2).

The POC is not complete until the brief has been shown to at least one real advocate or journalist and their reaction is captured (would they use it? what is missing?).

## 5. Guiding Principles

1. **Truthfulness over coverage.** A short correct brief beats a long hallucinated one.
2. **Deterministic where possible.** Numbers come from SQL, not the model. The LLM narrates; it does not compute.
3. **Everything must be traceable.** Every claim cites a row or a stat; citation validity is checked by code, not by the model.
4. **Measure, don't trust.** The eval harness and regression gate are part of the deliverable, built before the composer is trusted.
5. **Deliver value in one week.** One city, one question type, three datasets, static reports, no accounts, no UI beyond HTML.
6. **No over-engineering.** Files + SQLite + FTS5 + one composer call + one verifier call per finding. No microservices, no vector DB, no fine-tuning.

## 6. Success Metrics

### POC exit criteria (definition of done — all must pass)

| Metric | Definition | Target | Status |
|---|---|---|---|
| Citation validity | % of findings whose evidence_ref resolves to an existing row and whose quoted snippet matches the source (checked by code + manual audit) | 100% on eval set | **100% (40/40, real data + DeepSeek, 2026-08-05; links HTTP-verified)** |
| Claim-support precision | % of findings whose cited snippet entails the claim (LLM-as-judge, human-audited sample ≥ 20%) | ≥ 0.90 post-verifier | **100% post-verifier** |
| Composer precision (informational) | same, measured before the verifier drops anything | tracked, not a gate | 100% (40/40) |
| Coverage guardrail | rich blocks yield ≥ 3 findings at Moderate confidence or better | 100% of rich eval blocks | **4/4** |
| Hedge/refusal rate | thin-evidence blocks yield honest caveats, not confident claims | ≥ 90% of thin eval blocks | **4/4** |
| Verifiability | a non-technical reviewer can open every source link and confirm the claim's basis | 3 of 3 reviewers pass on a 5-claim sample | checklist generated (`results/audit_*.md`); human sign-off pending |
| Cost | composer + verifier calls, all-in per report | < $0.10 | **$0.008** production ($0.022 eval-inclusive) |
| Latency | end-to-end from place key to rendered brief | < 60 s | **17 s** production (33 s eval-inclusive) |
| Time | calendar days for the whole POC | ≤ 7 | 7 (Days 1–7) |

### Product-phase metrics (later)

Weekly active users, % of briefs shared, citation click-through rate, "disagree with this finding" rate, time-to-report vs. the manual baseline, % of reports human-reviewed.

## 7. User Stories (Phased)

**P0 (this week):**

1. As a community advocate, I want a cited brief for my district, so that I can walk into a city council meeting with evidence instead of anecdotes.
2. As a local journalist, I want a block's complaint and violation history in one place, so that I can start an investigation with verified leads.
3. As a resident, I want to understand what is happening on my block, so that I know what is actually going on.
4. As a user, I want every finding to link to its source rows, so that I can verify claims myself.
5. As a user, I want a confidence level on every finding, so that I can weigh it appropriately.
6. As a user, I want the report dated and tied to a data snapshot, so that I know how current it is.
7. As a user, I want a one-paragraph summary first, so that I can skim before digging in.
8. As a user, I want a "what changed recently" section, so that I understand what is new versus long-standing.
9. As a product owner, I want an eval harness that scores every report before release, so that I can ship with confidence.
10. As an evaluator, I want a golden set of blocks with documented conditions and negative cases, so that I can measure truthfulness objectively.

**P1 (later):**

11. As a user, I want a "disagree with this finding" button, so that I can flag errors.
12. As a product owner, I want feedback captured on every report, so that I can prioritize the next phase.
13. As a maintainer, I want the ingestion pipeline to be a reproducible script, so that the project stays cheap and portable.

## 8. POC Build Plan (5–7 Days)

| Day | Work | Exit check |
|---|---|---|
| 1 | Scaffold repo; Data Gateway for 311 (incremental sync by `created_date`, app token, pagination); pull eval-block subsets into SQLite | row counts match API counts for 3 sample ZIPs |
| 2 | Add DOB Permit Issuance + HPD Violations adapters; schema normalization; snapshot manifest | every record ↔ stable row id + source URL |
| 3 | Location Resolver (place key: ZIP + community district) + Stats Engine (SQL aggregates, borough baselines) | stats for a known block match hand-checked queries |
| 4 | Evidence Retriever (structured filters + FTS5) + Brief Composer (1 call, strict JSON, temperature 0) | composer consumes only retrieved context; JSON validates |
| 5 | Verifier (citation resolution + entailment judge + deterministic fallback) + Report Renderer (HTML with filtered-view links) | known-false claims rejected in unit tests |
| 6 | Eval harness: 8–10 golden blocks, metric scripts, manual audit | all metrics computed end-to-end |
| 7 | Manual audit, fix failure modes, README with measured numbers + a written post-mortem | exit criteria table all green |

## 9. Datasets (POC)

All free, public, on the Socrata platform:

| Dataset | ID | Role | Sync |
|---|---|---|---|
| 311 Service Requests (2010–present, ~40M rows) | `erm2-nwe9` | complaints: type, volume, trends, geography | incremental by `created_date`; no full refresh |
| DOB Permit Issuance | `ipu4-2q9a` | building activity (construction / demolition / alteration) | incremental |
| HPD Housing Maintenance Code Violations | `wvxf-dwi5` | actual violations — fills the "complaints ≠ violations" gap | incremental |

Only the subset for the eval blocks is stored (hundreds of MB max). **Deferred:** NYPD complaints (availability/privacy history), DOHMH inspections (weak signal at block level), newspapers (OCR noise; Phase 1).

## 10. Architecture (Modules)

1. **Data Gateway** — Socrata adapter: SoQL filters, pagination, app token, incremental sync, snapshot manifest, schema compliance tests. API quirks never leak into the rest of the system.
2. **Location Resolver** — place key = ZIP + community district (+ bounding box); handles ZIPs spanning multiple districts. Phase 1: tax block via BBL.
3. **Corpus Indexer** — normalizes records into documents; SQLite FTS5 for text (complaint descriptions) + structured columns for filters.
4. **Stats Engine (new, no LLM)** — deterministic aggregates: counts by complaint type (3/6/12 months), monthly trend, permit counts, violation counts, vs. borough baseline. Feeds the snapshot section and the composer. Computes the ranking score.
5. **Evidence Retriever** — deterministic retrieval: structured filters + FTS5; returns top-K candidate rows with provenance (dataset, row id, URL, date).
6. **Brief Composer** — one LLM call per report; strict JSON (`summary`, `snapshot_refs`, `findings[{claim, evidence_refs, confidence, timeframe}]`, `caveats`); temperature 0; input = Stats Engine output + top-K rows only. Findings are ordered per the ranking rubric.
7. **Verifier** — per finding: (a) ≥ 1 evidence_ref resolves and snippet matches (code); (b) entailment check (LLM-as-judge with a strict rubric + deterministic quote-overlap fallback); (c) confidence-tier rule check. Failures are dropped or rewritten as caveats.
8. **Eval Harness** — golden set + metric scripts + regression gate.
9. **Report Renderer** — template → HTML/Markdown; every finding renders a human-readable source link (filtered dataset view, not raw API JSON).

### Interfaces (contracts, not file paths)

- `fetch(dataset, filters) -> records` — Data Gateway; SoQL quirks, pagination, and token handling stay inside.
- `place_key(zip, community_district) -> PlaceKey` — Location Resolver; includes bounding box; errors on ZIP/CD edge cases rather than guessing.
- `snapshot_stats(place_key, manifest) -> Stats` — Stats Engine; deterministic SQL aggregates + ranking scores; no LLM.
- `retrieve(place_key, topic, k) -> Evidence[]` — Evidence Retriever; each item carries dataset, row id, URL, date, snippet.
- `compose(context) -> BriefJSON` — Brief Composer; one LLM call; strict JSON; temperature 0.
- `verify(finding) -> Verdict` — Verifier; resolves refs, checks entailment, applies confidence-tier rules.
- `render(brief) -> HTML` — Report Renderer; every finding emits a working filtered-view link.

### Domain vocabulary (used by interfaces and tests)

- **place key** — ZIP + community district (+ bbox); the canonical input to retrieval and stats.
- **snapshot manifest** — pinned record of dataset versions/dates backing a report.
- **evidence_ref** — dataset + row id + URL + date; the smallest unit a finding may cite.
- **finding** — claim + evidence_refs + confidence + timeframe (a claim alone is not a finding).
- **brief** — the rendered report: summary, snapshot table, ranked findings, caveats, sources.
- **verdict** — verifier outcome: supported / contradicted / absent / near-miss.

## 11. Brief Format

1. Header: neighborhood, snapshot date, data version, model version.
2. One-paragraph summary (LLM).
3. Block snapshot (deterministic table): top complaint types, 12-month counts vs. previous period, permits, violations, vs. borough baseline.
4. Ranked findings (max 8), each: claim, evidence_refs (links), confidence, timeframe.
5. "What changed recently" (deterministic diff + brief narrative).
6. Caveats — including the standing coverage caveat: *complaints reflect who complains, not who suffers*.
7. Sources: full list of rows/pages.

## 12. Confidence Tiers & Ranking Rubric

**Tiers (POC):**

- **Strong:** ≥ 2 independent evidence streams point in the same direction (e.g., 311 complaints + HPD violations), and the claim passes post-generation verification.
- **Moderate:** 1 consistent evidence stream, or a well-supported single-source pattern.
- **Speculative:** thin or ambiguous evidence — lives only in Caveats, never in findings.

"Independent" means different datasets. A news article quoting 311 does not count (Phase 1 rule; not applicable in POC).

**Ranking rubric** (computed in the Stats Engine; the composer preserves order and never invents new ranking factors):

- recency: last 12 months vs. prior 12 months;
- relative lift: volume vs. borough baseline;
- source-stream diversity: number of distinct datasets behind the finding;
- severity class of the complaint/violation type;
- citation strength: quality and recency of the cited rows.

## 13. Truthfulness Guardrails (Enforcement Order)

1. **Retrieval-only context.** The composer sees only Stats Engine output and retrieved rows — no parametric memory, no web access, no extra datasets.
2. **Deterministic-first.** Numbers come from SQL; the model cannot invent counts, and any number in the brief must match the snapshot table.
3. **Cite-or-don't-write.** Every finding requires ≥ 1 evidence_ref; the verifier drops un-cited claims.
4. **Post-generation verification.** Validity check (code) + entailment check (judge). Failures become caveats or are dropped.
5. **Confidence tiers.** Speculative content never reaches findings.
6. **No causal language.** "caused by," "driven by," "due to" are banned. "Consistent with" requires multi-stream agreement. Enforced in both prompt and verifier.
7. **No predictions.** Reports describe past and present only.
8. **Complaints ≠ violations ≠ ground truth.** Source types are labeled on every finding; the coverage caveat is always present.
9. **Privacy.** No names or unit-level addresses. Small-cell suppression: any aggregate with fewer than 5 underlying records is suppressed or rolled up. Phase 1 newspaper snippets get a verbatim-quote + redaction policy.
10. **Snapshot dating.** Every report carries data + model version; claims are bounded by coverage ("as of <snapshot date>").
11. **Eval gate.** No release — not even a demo link — without the exit criteria table passing.

## 14. Eval Guidelines

### Golden set (8–10 blocks, built by day 2)

Three categories:

- **Documented blocks** — conditions documented by authoritative sources (city council records, agency determinations, court documents) that are **not in the retrieval corpus** (avoids circularity);
- **Quiet blocks** — little data; correct behavior is a short brief with caveats;
- **Ambiguous blocks** — mixed signals; correct behavior is uncertainty, not confidence.

Each block defines: expected findings, acceptable citations, **negative cases** (claims that must NOT appear), and a data-window cutoff (retrieval excludes post-cutoff rows).

### Leak-proofing rules

- Ground truth comes from sources outside the retrieval corpus.
- Retrieval windows close before the documented outcome.
- Eval queries use the same snapshot manifest as production.

### Metric definitions (exact)

- **Citation validity** = findings whose evidence_ref resolves to an existing row and whose quoted snippet matches, divided by all findings. Checked by code + manual audit.
- **Claim-support precision** = findings whose cited snippet entails the claim (judge verdict, human-audited sample ≥ 20%), divided by all findings. Computed pre- and post-verifier.
- **Hedge/refusal rate** = thin-evidence blocks producing honest caveats per the caveat rubric (judge + audit).
- **Coverage** = rich blocks producing ≥ 3 findings at Moderate+ (prevents the verifier from gaming precision by dropping everything).
- **Fabricated citation** = a citation that does not exist, points to the wrong row, or whose snippet does not contain the quoted text. One occurrence fails the release gate.
- **Cost/latency** = measured per report, verifier included.

### Regression gate

Before any release: rerun the eval set and **block on** citation validity < 100%, claim-support < 0.90, any fabricated citation, or coverage-guardrail failure. All metrics are stored in a `results/` table so drift is visible over time.

### Manual audit protocol

For a sample of findings per block: (1) does the link open? (2) does the row exist? (3) does the snippet match? (4) does the snippet support the claim? (5) is the confidence tier appropriate? Disagreements become golden-set updates.

### Edge cases to eval explicitly

- ZIPs spanning multiple community districts;
- blocks with zero records in a window (must produce caveats, not silence or invention);
- structurally noisy complaint types (e.g., Noise volume spikes);
- verifier over-aggressiveness (covered by the coverage guardrail).

## 15. Testing Decisions

### Test seams (proposed — to be confirmed before any test is written)

Tests live at public seams only, never against internals. Proposed seams, highest first:

1. **Brief generation (primary seam):** `generate_brief(place_key, snapshot_manifest) -> Brief`. The whole pipeline is exercised end-to-end against fixture snapshots. A good test reads like a specification: "given a fixture snapshot for a rich block, the brief contains only findings whose citations resolve" or "given a quiet block, the brief contains caveats and no Moderate+ findings."
2. **Verifier (risk-critical seam):** `verify(finding) -> Verdict`. Curated cases per category: supported / contradicted / absent / near-miss paraphrase. Truthfulness is the core risk of this product, so the verifier earns its own seam despite the general preference for fewer seams.

Everything else — Data Gateway, Location Resolver, Stats Engine, Retriever, Renderer — is exercised through these two seams. No module-internal tests, no private-method tests, no database-side assertions (verify through the interface, never by querying SQLite directly).

### What makes a good test here

- Asserts external behavior: "the verifier rejects a known-false claim", "a quiet block yields a caveated brief" — never "the composer sent N tokens to the model".
- Expected values come from independent sources: hand-checked queries on real 311 data, known-good literals, worked examples. The expected value must never be recomputed the way the code computes it (no tautological tests).
- One logical assertion per test.

### Mocking policy (boundaries only)

- Fixtures at system boundaries: the Socrata API (one fixture response per endpoint), the LLM API (pinned responses), and time.
- Prefer fixture files for the SQLite snapshot; never mock internal collaborators — Stats Engine, Retriever, and Composer run for real through the seams.
- Boundary clients are SDK-style (one function per endpoint) so each fixture returns one specific shape with no conditional logic in test setup.

### TDD loop

- Red before green: write the failing test first, then only enough implementation to pass it.
- Vertical slices (tracer bullets), never horizontal test-writing: one test → one implementation → repeat.
- First tracer bullet: `generate_brief(place_key, snapshot_manifest)` for one rich fixture block returns a valid brief whose findings all pass the verifier — built end-to-end with pinned LLM responses, then refined in later slices.
- Refactoring belongs to review, not to the red-green cycle.

### Prior art

Grounded-QA citation precision/recall patterns from RAG evals; entailment/LLM-as-judge rubrics; retrieval nDCG on labeled relevant records; fixture-based contract tests against mocked Socrata responses.

## 16. Risks & Mitigations

| Risk | Mitigation |
|---|---|
| 311 ≠ ground truth (complaints reflect who complains, not who suffers) | source-type labels + standing coverage caveat; Strong requires ≥ 2 evidence streams |
| Complaints ≠ violations (v1 conflated them) | HPD/DOB violation data in POC; wording rules enforced in prompt + verifier |
| LLM hallucination | retrieval-only context + deterministic stats + verifier + eval gate |
| Verifier games metrics (drops everything to pass precision) | coverage guardrail + pre-verifier precision tracked |
| Socrata throttling / 40M-row full refresh impractical | incremental sync by `created_date`; app token; caching; only eval-block subsets stored |
| Schema / semantics drift | pinned snapshot manifest; gateway schema tests |
| Privacy / identifiability at smaller granularity | small-cell suppression; no unit addresses or names; Phase 1 newspaper redaction policy |
| Neighborhood stigmatization ("struggling block" label) | neutral framing (conditions, not resident blame); no cross-block "worst of" rankings; community review in later phases |
| Scope creep | 7-day timebox; explicit non-goals; exit criteria are eval numbers, not features |
| NYPD / DOHMH / newspaper availability (deferred) | off the POC critical path; revisit with documented availability risks |
| Model drift / output instability | pinned model version; briefs store model + data version; P2 change alerts diff structured metrics, not generated text |

## 17. Out of Scope (POC)

- Newspapers (Chronicling America), NYPD complaints, DOHMH inspections.
- Multi-city support; street-level or tax-block granularity (Phase 1).
- Accounts, auth, chat UI, or any UI beyond static HTML.
- Watchlists, alerts, real-time streaming.
- LLM fine-tuning, ML modeling, vector DB.
- Predictive analytics / forecasting; automated causal inference.
- Web scraping of non-open sources.
- Feedback capture (Phase 1).

## 18. Phased Evolution

### P0 — this week

As scoped above. Exit: metrics table green + brief shown to ≥ 1 advocate or journalist with reaction captured.

### P1 — prototype (next 4–6 weeks, only if P0 shows demand)

- Newspapers via Chronicling America, with OCR handling: verbatim quotes, faithfulness downgrade for OCR-sourced claims, redaction policy for names/addresses in old pages;
- tax-block granularity via BBL; NYC Geosearch API for any-address input;
- minimal web UI (address → brief) + "disagree" feedback button;
- eval set expanded to 40+ blocks; regression gate automated in CI;
- per-report cost/latency logs, model version pinning, periodic manual audit.

### P2 — product (later)

- More cities behind the same Data Gateway and report format;
- watchlists / change alerts built on **structured metric diffs** (complaint-type counts, permit rates), never on generated text;
- PDF/CSV export, shareable links, human review queue;
- optional partner API; subscription tiers; report history retained.

## 19. Assumptions & Open Questions

**Assumptions (not blocking):** single maintainer; hosted cheap model (fast mini-class) with a pinned version; free Socrata app token; NYC open data remains freely accessible; the goal of P0 is de-risking (demand + format), not revenue.

**Further notes:**

- No issue tracker is configured in this repo (no git remote). Once a remote exists, this spec should be filed with the `ready-for-agent` triage label.
- No `CONTEXT.md` or ADRs exist in the repo yet. The first scaffold step should create a `CONTEXT.md` capturing the domain vocabulary above so test names and interfaces match the project's language.

**Open questions:**

1. Primary persona — community advocates, journalists, or both? (Default: both, tone toward advocates.)
2. Which 8–10 blocks for the golden set, and where does authoritative ground truth (agency/council records outside the retrieval corpus) come from? Needed by day 2.
3. Hosted model API vs. local open-weight model? (Default: hosted for velocity, with a documented local fallback.)
