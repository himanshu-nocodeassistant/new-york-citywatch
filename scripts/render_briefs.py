#!/usr/bin/env python3
"""Render live sample briefs to standalone HTML (docs/briefs/<block>.html).

Runs the real pipeline (live LLM from .env) for the requested golden blocks
and writes each rendered brief plus an index page, so the report output can
be eyeballed by a human without reading the eval tables.

Usage:
  python3 scripts/render_briefs.py                          # default sample set
  python3 scripts/render_briefs.py --block rich-park-slope  # one block
  python3 scripts/render_briefs.py --outdir /tmp/briefs
"""

from __future__ import annotations

import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from blockbrief.brief import PlaceKey  # noqa: E402
from blockbrief.config import load_env  # noqa: E402
from blockbrief.eval import load_golden_set  # noqa: E402
from blockbrief.llm import create_llm  # noqa: E402
from blockbrief.pipeline import generate_brief  # noqa: E402
from blockbrief.render import render  # noqa: E402

DEFAULT_BLOCKS = [
    "rich-park-slope",
    "documented-heat-hpd",
    "documented-demolition",
    "spanning-uws",
    "quiet-chelsea",
]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Render live sample briefs to HTML.")
    parser.add_argument("--golden-set", default="eval/golden_set.json", help="golden set JSON (use eval/golden_set_real.json for real blocks)")
    parser.add_argument("--data-dir", default=None, help="resolve block manifests under <dir>/<block_id>/manifest.json (real ingested snapshots)")
    parser.add_argument("--block", action="append", default=None, help="golden block id (repeatable)")
    parser.add_argument("--all", action="store_true", help="render every golden block")
    parser.add_argument("--outdir", default="docs/briefs")
    args = parser.parse_args(argv)

    load_env()
    golden = {block["id"]: block for block in load_golden_set(args.golden_set)}
    if args.data_dir:
        for block in golden.values():
            block["manifest"] = f"{args.data_dir.rstrip('/')}/{block['id']}/manifest.json"
    requested = list(golden) if args.all else (args.block or DEFAULT_BLOCKS)
    missing = [block_id for block_id in requested if block_id not in golden]
    if missing:
        print(f"unknown block id(s): {missing}", file=sys.stderr)
        return 1

    out = pathlib.Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)
    llm = create_llm()
    index_lines = ["# Sample block briefs (live render)", ""]

    for block_id in requested:
        block = golden[block_id]
        place_spec = block["place"]
        place = PlaceKey(
            zip_code=place_spec["zip_code"],
            community_district=place_spec["community_district"],
            bbox=tuple(place_spec["bbox"]) if place_spec.get("bbox") else None,
        )
        brief = generate_brief(
            place,
            block["manifest"],
            llm,
            max_findings=block.get("expected", {}).get("max_findings", 8),
        )
        html = render(brief)
        target = out / f"{block_id}.html"
        target.write_text(html)
        index_lines.append(
            f"- [{block_id}]({block_id}.html) — {len(brief.findings)} finding(s), "
            f"{len(brief.caveats)} caveat(s), total {brief.snapshot_table.get('total_records')} records"
        )
        print(f"[{block_id}] {len(brief.findings)} findings -> {target}")

    (out / "index.md").write_text("\n".join(index_lines) + "\n")
    usage = llm.usage_summary()
    print(
        f"rendered {len(requested)} brief(s) to {out}/ · "
        f"{usage['composer_calls']} composer + {usage['judge_calls']} judge calls · "
        f"${llm.cost_estimate():.4f} · {usage['seconds']:.1f}s"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
