#!/usr/bin/env python3
"""Eval harness CLI: offline (pinned fixtures) or live (real LLM) run + gate.

Offline mode is deterministic and needs no keys — the per-block pinned
responses in eval/responses/ stand in for the LLM and the judge always
supports. Live mode uses the OpenAI-compatible client from blockbrief.llm
(keys in .env) and produces real measured cost/latency numbers. Both modes
write results/ and apply the PRD section 14 regression gate.

Usage:
  python3 scripts/eval_cli.py --mode offline
  python3 scripts/eval_cli.py --mode live --limit 2
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from blockbrief import eval as evalmod
from blockbrief.config import load_env
from blockbrief.llm import create_llm


def _fixture_llm():
    """Offline double: judge always supports (composer responses are injected per block)."""

    class FixtureLlm:
        def judge_entailment(self, finding: dict) -> dict:
            return {"status": "supported"}

    return FixtureLlm()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run the City Watch eval harness.")
    parser.add_argument("--mode", choices=("offline", "live"), default="offline")
    parser.add_argument("--golden-set", default=evalmod.DEFAULT_GOLDEN_SET)
    parser.add_argument("--results-dir", default=evalmod.DEFAULT_RESULTS_DIR)
    parser.add_argument("--limit", type=int, default=None, help="run only the first N golden blocks")
    parser.add_argument("--data-dir", default=None, help="resolve block manifests under <dir>/<block_id>/manifest.json (real ingested snapshots)")
    parser.add_argument("--block", action="append", default=None, help="run only these block ids (repeatable)")
    args = parser.parse_args(argv)

    load_env()
    golden = evalmod.load_golden_set(args.golden_set)
    if args.block:
        golden = [block for block in golden if block["id"] in args.block]
        missing = [block_id for block_id in args.block if block_id not in {b["id"] for b in golden}]
        if missing:
            print(f"unknown block id(s): {missing}", file=sys.stderr)
            return 2
    if args.mode == "offline" and any(not block.get("llm_fixture") for block in golden):
        print("offline mode needs pinned llm_fixture responses per block; use eval/golden_set.json", file=sys.stderr)
        return 2
    if args.data_dir:
        for block in golden:
            block["manifest"] = f"{args.data_dir.rstrip('/')}/{block['id']}/manifest.json"
    if args.mode == "offline":
        llm = _fixture_llm()
        judge = lambda finding: "supported"
        responses = {
            block["id"]: json.loads(pathlib.Path(block["llm_fixture"]).read_text())
            for block in golden
        }
    else:
        llm = create_llm()
        judge = None
        responses = None

    report = evalmod.run_eval(
        llm,
        golden_set=golden,
        results_dir=args.results_dir,
        limit=args.limit,
        judge=judge,
        responses=responses,
    )
    aggregate = report["aggregate"]
    print(f"eval {report['meta']['mode']} · {aggregate['blocks']} blocks")
    print(f"  citation validity       {aggregate['citation_validity']['rate']:.1%} ({aggregate['citation_validity']['valid']}/{aggregate['citation_validity']['total']})")
    print(f"  claim support (pre)     {aggregate['claim_support_pre']['rate']:.1%}")
    print(f"  claim support (post)    {aggregate['claim_support_post']['rate']:.1%}")
    print(f"  coverage                {aggregate['coverage']['passed']}/{aggregate['coverage']['required']} rich blocks")
    print(f"  hedge/refusal           {aggregate['hedge_refusal']['passed']}/{aggregate['hedge_refusal']['required']} thin blocks")
    print(f"  fabricated citations    {aggregate['fabricated_citations']}")
    print(f"  negative-case violations {aggregate['negative_case_violations']}")
    print(f"  cost                    ${aggregate['cost_usd']:.4f} · latency {aggregate['latency_seconds']:.2f}s")
    print(f"  report                  {report['paths']['report']}")

    try:
        evalmod.regression_gate(aggregate)
    except evalmod.EvalGateError as exc:
        print(f"GATE FAIL: {exc}")
        return 1
    print("GATE PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
