# Manual verification — City Watch block briefs

This is the self-contained runbook for verifying a block brief by hand. Use it
whenever you want to trust a specific brief's numbers and citations, or before
signing off the POC audit.

## 0. What a brief contains, and what each part must satisfy

| Part | Must satisfy |
|---|---|
| Summary | Numbers match the snapshot table; descriptive, never causal ("caused by", "driven by", "due to" are banned); no predictions |
| Snapshot table | Every count reproducible from the source data (see §3); benchmark rows (rank/share) reproducible from borough aggregates |
| Findings | Each cites ≥ 1 row that exists, belongs to the block, matches the claim's subject, and is dated inside the brief's window (§2) |
| Caveats | Honest; always includes the standing coverage caveat and the "stats from all N records; evidence is a sample" caveat |
| Sources | Every link opens (HTTP 200) and maps to the block |

## 1. The five checks per finding (citation vetting)

1. **Link opens.** The URL returns HTTP 200, not a 404.
2. **Row belongs to the block.** Open the row and check its location fields
   against the brief's place key. The neighborhood name is **never** in the
   row — it is derived from ZIP + community board:
   - 311: `incident_zip` + `community_board` (e.g. "06 BROOKLYN")
   - HPD: `zip` + `boro` + `communityboard` (board number only)
   - DOB: `zip_code` + `community_board` (e.g. "306" → BK06)
3. **Row matches the claim's subject.** E.g. a "CLASS A VIOLATION" claim cites
   a row with `class = A`; a heat claim cites a `HEAT/HOT WATER` complaint or
   a heat-related violation.
4. **Date inside the window.** The brief's 12-month window is
   `YYYY-07-01` → `YYYY-07-01` of the previous year (completed months only).
   The row's date must fall inside it.
5. **Counts reproduce independently.** One row never proves a count (§3).

Worked example (rich-park-slope, HPD row `19008063`): it opens; `zip=11217`,
`communityboard=6` → BK06 = the block; `class=A` matches the "CLASS A
VIOLATION" claim; `approveddate=2026-06-16` is in window. ✓✓✓✓

## 2. Reproducing a count (the API method)

Every number in the snapshot table comes from the same filter that built it:
place key (zip + CD) + label + completed-month window. Reproduce with the SODA
API:

```text
https://data.cityofnewyork.us/resource/wvxf-dwi5.json?$select=count(*)
  &$where=zip='11217' AND communityboard='6' AND class='A'
  AND approveddate >= '2025-07-01T00:00:00'
  AND approveddate < '2026-07-01T00:00:00'
```

From a terminal:

```bash
curl -sG "https://data.cityofnewyork.us/resource/wvxf-dwi5.json" \
  --data-urlencode "\$select=count(*)" \
  --data-urlencode "\$where=zip='11217' AND communityboard='6' AND class='A' AND approveddate >= '2025-07-01T00:00:00' AND approveddate < '2026-07-01T00:00:00'"
```

Dataset field mapping:

| Dataset | ID | Count field to use | Place fields |
|---|---|---|---|
| 311 | `erm2-nwe9` | `created_date`, `complaint_type` | `incident_zip`, `community_board` |
| DOB | `ipu4-2q9a` | `dobrundate` (run date; issuance dates are stale), `permit_type` | `zip_code`, `community_board` |
| HPD | `wvxf-dwi5` | `approveddate`, `class` | `zip`, `boro`, `communityboard` |

Borough aggregates (for the "X% of borough total" rows) come from the same API
with `$select=<label>,count(*)` + `$group=<label>` and a borough filter.

## 3. Verifying the ZIP benchmark rows

The snapshot table's "vs borough ZIPs" rows show, per label: the block's ZIP
count, its rank among the borough's ZIPs, and its share of the borough total.
To re-check one:

```text
$select=incident_zip,count(*)&$group=incident_zip
&$where=complaint_type='HEAT/HOT WATER' AND borough='BROOKLYN' AND <window>
```

Sort the result by count: the block's ZIP's position is its rank. The share =
ZIP count / sum of all ZIP counts.

## 4. Where everything lives

| What | Where |
|---|---|
| Rendered briefs (HTML, for review) | `docs/briefs/*.html` (index: `docs/briefs/index.md`) |
| Eval results (per finding + verdicts) | `results/eval_*.json`, `results/findings_*.jsonl` |
| Automated audit + human checklist | `results/audit_*.md` (regenerate: `python3 scripts/audit.py --verify-links`) |
| Real snapshots + manifests (gitignored) | `data/eval_blocks/<block>/snapshot.jsonl` + `manifest.json` |
| Golden set (expected findings, negative cases) | `eval/golden_set_real.json` |
| This runbook | `docs/vetting.md` |

## 5. Commands to regenerate everything

```bash
python3 -m unittest discover -s tests -t .          # 155 tests, offline
python3 scripts/ingest_eval_blocks.py --golden-set eval/golden_set_real.json --block all \
    --since 2025-07-01 --snapshot-date 2026-07-01 --outdir data/eval_blocks \
    --version real-2 --model-version deepseek-chat --with-borough-baselines --fresh
python3 scripts/eval_cli.py --mode live --golden-set eval/golden_set_real.json --data-dir data/eval_blocks
python3 scripts/render_briefs.py --golden-set eval/golden_set_real.json --data-dir data/eval_blocks --all
python3 scripts/audit.py --verify-links
```

## 6. Reviewer checklist (copy this into your review)

```text
Brief: ______________   Date: ______________   Reviewer: ______________

Findings checked: ____ of ____ (>= 20%)

Per finding: [ ] link opens  [ ] row is on-block (zip + CD)
  [ ] row subject matches claim  [ ] date in window
  [ ] count reproduces via $select=count(*)  [ ] no causal/prediction language

Snapshot: [ ] totals reproduce  [ ] benchmark ranks/shares reproduce
Caveats:  [ ] standing coverage caveat present  [ ] thin-data caveats honest
Sources:  [ ] every link HTTP 200

Verdict:  PASS / FAIL — issues: ______________________________
```

## 7. Known limitations & current status (2026-08-10)

- **Counts may be understated until re-ingestion completes.** A manual review
  found the ingest pull was dropping rows (offset pagination without `$order`;
  e.g. rich-park-slope's "CLASS A VIOLATION: 436" should be 646). The gateway
  fix is committed and verified (HPD zip pull now matches `count(*)`
  exactly), but the snapshots had not been re-ingested when this doc was
  written (Socrata DNS was down). **Re-run the ingest + eval + render commands
  in §5 before trusting exact counts.**
- Housing-unit denominators are Phase 1, so `expected`/`lift` are `None`; the
  high/low context comes from the ZIP benchmark rows instead.
- DOB permit activity rarely appears in 12-month windows (issuance dates are
  stale); briefs are 311+HPD-driven.
- The eval's "documented" expectations are grounded in real aggregate counts
  but were authored by the build; a reviewer's disagreement is a golden-set
  update, not a code bug (record it in the postmortem).
