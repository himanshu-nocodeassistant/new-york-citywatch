#!/usr/bin/env python3
"""Manual-audit protocol automation (PRD section 14).

Automates every check that can be done in code — link shape, row existence,
snippet match, quote-overlap entailment — and prints a reviewer checklist for
the checks that need a human (does the link open, is the confidence tier
appropriate, does the snippet really support the claim) on a >=20% sample of
findings per block, matching the PRD's human-audit sample rule.

Usage:
  python3 scripts/audit.py                      # latest results/eval_*.json
  python3 scripts/audit.py --results results/eval_2026-08-04T17-21-36.json
"""

from __future__ import annotations

import argparse
import glob
import json
import pathlib
import sys
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from blockbrief import gateway  # noqa: E402

DATASET_IDS = {"311": "erm2-nwe9", "DOB": "ipu4-2q9a", "HPD": "wvxf-dwi5"}


def latest_results(results_dir: str = "results") -> str:
    matches = sorted(glob.glob(f"{results_dir}/eval_*.json"))
    if not matches:
        raise SystemExit(f"no eval results under {results_dir}/ — run scripts/eval_cli.py first")
    return matches[-1]


def audit_block(block: dict, sample_rate: float, verify_links: bool = False) -> dict:
    records = gateway.load_records(block["manifest"])
    findings = block.get("findings", [])
    sample_size = max(1, round(sample_rate * len(findings))) if findings else 0
    audited = []
    failures = []
    for finding in findings:
        checks = _automated_checks(finding, records, verify_links)
        if any(not check["ok"] for check in checks["checks"]):
            failures.append(finding["claim"])
        audited.append({"claim": finding["claim"], "checks": checks, "manual": False})
    # Deterministic >=20% human-audit sample (sorted by claim for reproducibility).
    for finding in sorted(findings, key=lambda f: f["claim"])[:sample_size]:
        for item in audited:
            if item["claim"] == finding["claim"]:
                item["manual"] = True
    return {
        "id": block["id"],
        "category": block["category"],
        "findings": len(findings),
        "sample_size": sample_size,
        "failures": failures,
        "audited": audited,
    }


def _automated_checks(finding: dict, records: list[dict], verify_links: bool = False) -> dict:
    checks = []
    for ref in finding["evidence_refs"]:
        expected_id = DATASET_IDS.get(ref["dataset"])
        url_id = ref["row_id"].split("-")[0] if ref["dataset"] == "DOB" else ref["row_id"]
        link_ok = bool(expected_id) and expected_id in ref["url"] and url_id in ref["url"]
        row = next(
            (r for r in records if r["dataset"] == ref["dataset"] and r["row_id"] == ref["row_id"]),
            None,
        )
        snippet_ok = row is not None and ref["snippet"] in row["description"]
        overlap = row is not None and (finding["claim"] in ref["snippet"] or ref["snippet"] in finding["claim"])
        link_status = _link_status(ref["url"]) if verify_links else None
        checks.append(
            {
                "dataset": ref["dataset"],
                "row_id": ref["row_id"],
                "url": ref["url"],
                "link_ok": link_ok,
                "link_status": link_status,
                "row_exists": row is not None,
                "snippet_matches": snippet_ok,
                "quote_overlap": overlap,
                "ok": link_ok and (link_status in (None, 200)) and row is not None and snippet_ok,
            }
        )
    return {"checks": checks}


def _link_status(url: str) -> int | None:
    """HEAD the source URL; None when not verifying, 0 when unreachable."""
    try:
        request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "curl/8"})
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception:
        return 0


def render_report(results: dict, audits: list[dict], out_path: pathlib.Path) -> str:
    lines = [
        "# Manual audit — City Watch eval",
        "",
        f"Run: {results['meta']['timestamp']} · mode {results['meta']['mode']}",
        "",
        "## Automated checks (code)",
        "",
        "| Block | Findings | Sample (human) | Failures |",
        "|---|---|---|---|",
    ]
    for audit in audits:
        lines.append(
            f"| {audit['id']} | {audit['findings']} | {audit['sample_size']} | {len(audit['failures'])} |"
        )
    total_failures = sum(len(a["failures"]) for a in audits)
    lines.append("")
    if total_failures:
        lines.append(f"**Automated failures: {total_failures}**")
        for audit in audits:
            for claim in audit["failures"]:
                lines.append(f"- {audit['id']}: {claim!r}")
    else:
        lines.append("**No automated failures — every cited row exists and every snippet matches.**")
    lines += ["", "## Human checklist (reviewer)", "", "For each sampled finding:", ""]
    for audit in audits:
        lines.append(f"### {audit['id']}")
        for item in audit["audited"]:
            if not item["manual"]:
                continue
            for check in item["checks"]["checks"]:
                status = f"HTTP {check['link_status']}" if check["link_status"] is not None else "not checked"
                lines.append(
                    f"- [ ] open link opens: {check['url']} ({status})  "
                    f"· row exists: {check['row_exists']} · snippet matches: {check['snippet_matches']}"
                )
            lines.append(f"  - claim: {item['claim']}")
            lines.append(f"  - [ ] confidence tier appropriate · [ ] snippet supports claim (no causal/prediction language)")
    out_path.write_text("\n".join(lines) + "\n")
    return str(out_path)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Automate the PRD manual-audit protocol.")
    parser.add_argument("--results", default=None, help="eval results JSON (default: latest)")
    parser.add_argument("--sample-rate", type=float, default=0.2)
    parser.add_argument("--outdir", default="results")
    parser.add_argument("--verify-links", action="store_true", help="HEAD-check every source URL (needs network)")
    args = parser.parse_args(argv)

    results_path = args.results or latest_results()
    results = json.loads(pathlib.Path(results_path).read_text())
    audits = [audit_block(block, args.sample_rate, verify_links=args.verify_links) for block in results["blocks"]]
    stamp = datetime.now(timezone.utc).isoformat().replace(":", "-").replace("+00:00", "Z")
    report_path = pathlib.Path(args.outdir) / f"audit_{stamp}.md"
    audit_json = pathlib.Path(args.outdir) / f"audit_{stamp}.json"
    render_report(results, audits, report_path)
    audit_json.write_text(json.dumps(audits, indent=2) + "\n")

    failures = sum(len(a["failures"]) for a in audits)
    print(f"audited {len(audits)} blocks · {failures} automated failures · report {report_path}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
