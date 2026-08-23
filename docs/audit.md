# Manual audit protocol

Per PRD section 14, before any release a human audits a sample of findings per
block. The sample is at least 20% of findings per block (deterministically
selected, sorted by claim) and follows five checks:

1. Does the link open? (Socrata row-view URL)
2. Does the row exist? (automated: resolves against the snapshot records)
3. Does the snippet match? (automated: snippet is verbatim in the row text)
4. Does the snippet support the claim? (entailment — judge verdict + human
   check; the automated quote-overlap is a weak proxy, not a substitute)
5. Is the confidence tier appropriate? (Strong requires ≥2 independent
   evidence streams; speculative content never appears in findings)

Disagreements become golden-set updates: if the golden spec's expected
findings or negative cases were wrong, fix `eval/golden_set.json` and record
the change in the post-mortem. If the system was wrong, fix the code or prompt
and rerun `scripts/eval_cli.py --mode live`.

Run the automated portion with:

```bash
python3 scripts/audit.py
```

The generated `results/audit_<timestamp>.md` lists every sampled finding with
its links and checkboxes for steps 1, 4, and 5. The person doing the review
ticks the boxes. All boxes must be ticked for the release gate.
