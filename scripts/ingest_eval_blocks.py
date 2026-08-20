#!/usr/bin/env python3
"""Day 6 eval-block ingestion: zip-bounded Socrata pulls -> snapshots + manifests.

Always zip-bound (CONTEXT.md hardening note): full date-window scans of the
311/DOB tables stall on the live API, while zip-bounded windows are small.
Records upsert idempotently by (dataset, row_id); manifests are written
atomically with coverage-stamped baselines; an optional FTS5 corpus DB is
built from the fetched subset. Baselines are computed from the records the
script is given — pass ``--baseline-records`` pointing at full-borough pulls
for real borough numbers, otherwise the block subset is used with its
coverage stamps visible in the manifest (honest, not silently full-borough).

Usage:
  python3 scripts/ingest_eval_blocks.py --block all --since 2026-01-01
  python3 scripts/ingest_eval_blocks.py --block rich-park-slope --skip-fetch
  python3 scripts/ingest_eval_blocks.py --block all --since 2026-01-01 \
      --baseline-records data/borough_BK.jsonl --corpus data/corpus.db

Use ``--fresh`` when refreshing an existing output directory. Without it, the
idempotent upsert behavior intentionally preserves rows already in a snapshot;
that is useful for incremental syncs but unsafe for rebuilding a corrected
evaluation snapshot.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from blockbrief import corpus, gateway, ingest, location
from blockbrief.config import load_env
from blockbrief.eval import load_golden_set
from blockbrief.stats import window_bounds

DATASETS = ("311", "DOB", "HPD")
BOROUGH_NAMES = {"MN": "MANHATTAN", "BX": "BRONX", "BK": "BROOKLYN", "QN": "QUEENS", "SI": "STATEN ISLAND"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Ingest eval-block snapshots from Socrata.")
    parser.add_argument("--golden-set", default="eval/golden_set.json", help="golden set JSON to ingest (use eval/golden_set_real.json for real blocks)")
    parser.add_argument("--block", default="all", help="golden block id or 'all'")
    parser.add_argument("--since", default="2026-01-01", help="inclusive incremental-sync cutoff date")
    parser.add_argument("--snapshot-date", default=date.today().isoformat(), help="manifest snapshot date")
    parser.add_argument("--outdir", default="data/eval_blocks")
    parser.add_argument("--version", default="live-1")
    parser.add_argument("--model-version", default="", help="LLM model version stamped on the manifest")
    parser.add_argument("--page-size", type=int, default=250, help="Socrata page size for block pulls")
    parser.add_argument("--baseline-records", default=None, help="JSONL of full-borough records for baselines")
    parser.add_argument("--corpus", default=None, help="path to build an FTS5 corpus DB from fetched records")
    parser.add_argument("--skip-fetch", action="store_true", help="rebuild manifests from existing snapshots only")
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="remove each existing block snapshot before fetching; use for a clean rebuild",
    )
    parser.add_argument("--with-borough-baselines", action="store_true", help="compute real borough baselines via Socrata aggregation ($select/$group, no row transfer)")
    args = parser.parse_args(argv)

    if args.fresh and args.skip_fetch:
        parser.error("--fresh cannot be combined with --skip-fetch")

    load_env()
    blocks = [b for b in load_golden_set(args.golden_set) if args.block == "all" or b["id"] == args.block]
    if not blocks:
        print(f"no golden block matching {args.block!r}", file=sys.stderr)
        return 1

    baseline_records = ingest.read_records(args.baseline_records) if args.baseline_records else None
    window_start, window_end = window_bounds(args.snapshot_date, months=12)
    borough_baselines, zip_matrices = (
        _fetch_borough_data(blocks, window_start, window_end) if args.with_borough_baselines else (None, None)
    )
    for block in blocks:
        place_spec = block["place"]
        zip_code = place_spec["zip_code"]
        out_dir = f"{args.outdir}/{block['id']}"
        snapshot_path = f"{out_dir}/snapshot.jsonl"
        if not args.skip_fetch:
            if args.fresh:
                pathlib.Path(snapshot_path).unlink(missing_ok=True)
            for dataset in DATASETS:
                dataset_total = 0
                for chunk_start, chunk_end in month_windows(args.since, args.snapshot_date):
                    print(
                        f"[{block['id']}] fetching {dataset} "
                        f"(zip={zip_code}, since={chunk_start}, until={chunk_end}) ..."
                    )
                    records = gateway.fetch(
                        dataset,
                        {"zip": zip_code, "since": chunk_start, "until": chunk_end},
                        page_size=args.page_size,
                    )
                    ingest.upsert_records(snapshot_path, records)
                    dataset_total += len(records)
                    print(f"[{block['id']}]   {dataset} {chunk_start}: {len(records)} rows upserted")
                print(f"[{block['id']}]   {dataset}: {dataset_total} rows fetched across monthly chunks")

        all_records = ingest.read_records(snapshot_path)
        place = location.place_key(
            zip_code,
            place_spec["community_district"],
            bbox=tuple(place_spec["bbox"]) if place_spec.get("bbox") else None,
        )
        local = location.records_for(place, all_records)
        if borough_baselines is not None:
            baselines = borough_baselines
            label_counts = Counter(
                r["label"]
                for r in local
                if r.get("created_date") and window_start <= r["created_date"] < window_end
            )
            place_spec = {
                **place_spec,
                "zip_benchmarks": ingest.zip_benchmarks(
                    dict(label_counts),
                    zip_matrices[place_spec["community_district"][:2]],
                    borough=place_spec["community_district"][:2],
                    zip_code=zip_code,
                ),
            }
        else:
            baselines = ingest.compute_baselines(
                baseline_records if baseline_records is not None else all_records,
                window_months=12,
                snapshot_date=args.snapshot_date,
            )
        manifest = ingest.build_manifest(
            snapshot_date=args.snapshot_date,
            version=args.version,
            model_version=args.model_version,
            source_files=["snapshot.jsonl"],
            place=place_spec,
            baselines=baselines,
            bbox=tuple(place_spec["bbox"]) if place_spec.get("bbox") else None,
        )
        ingest.write_manifest(f"{out_dir}/manifest.json", manifest)
        if args.corpus:
            corpus.build_corpus(args.corpus, all_records)

        dated = sum(1 for r in all_records if r.get("created_date"))
        print(
            f"[{block['id']}] manifest {args.outdir}/{block['id']}/manifest.json · "
            f"{len(all_records)} records ({dated} dated, {len(local)} on place key) · "
            f"baseline coverage {baselines.get('coverage_start')}..{baselines.get('coverage_end')}"
        )
    return 0


def month_windows(since: str, until: str) -> list[tuple[str, str]]:
    """Return contiguous half-open calendar windows covering ``since..until``.

    Socrata queries over a full year can time out even when equivalent
    month-sized queries are responsive. The final chunk may be shorter than a
    month, which keeps arbitrary cutoffs exact and prevents post-cutoff rows.
    """
    start = date.fromisoformat(since)
    end = date.fromisoformat(until)
    if start >= end:
        raise ValueError("since must be earlier than until")
    windows = []
    cursor = start
    while cursor < end:
        if cursor.month == 12:
            next_month = date(cursor.year + 1, 1, 1)
        else:
            next_month = date(cursor.year, cursor.month + 1, 1)
        chunk_end = min(next_month, end)
        windows.append((cursor.isoformat(), chunk_end.isoformat()))
        cursor = chunk_end
    return windows


def _fetch_borough_data(blocks: list[dict], window_start: str, window_end: str) -> tuple[dict, dict]:
    """Real borough baselines + per-ZIP label matrices (server-side, no row transfer)."""
    boroughs = sorted({block["place"]["community_district"][:2] for block in blocks})
    baselines = {
        "window_months": 12,
        "coverage_start": window_start,
        "coverage_end": window_end,
    }
    matrices = {}
    for borough in boroughs:
        matrices[borough] = {}
        datasets = {}
        for dataset in DATASETS:
            filters = {"since": window_start, "until": window_end, "borough": BOROUGH_NAMES[borough]}
            counts = gateway.fetch_aggregate(dataset, dict(filters))
            datasets[dataset] = {
                "total": sum(counts.values()),
                "by_label": dict(sorted(counts.items())),
            }
            rows = gateway.fetch_aggregate_rows(
                dataset,
                dict(filters),
                group_by=(gateway.ZIP_FIELDS[dataset], gateway.LABEL_FIELDS[dataset]),
            )
            matrix = {}
            for row in rows:
                zip_ = str(row.get(gateway.ZIP_FIELDS[dataset]) or "").strip()
                label = gateway._normalize_label(dataset, str(row.get(gateway.LABEL_FIELDS[dataset]) or ""))
                count = gateway._count_value(row)
                if zip_ and label:
                    matrix.setdefault(zip_, {}).setdefault(label, 0)
                    matrix[zip_][label] += count
            matrices[borough][dataset] = matrix
            print(
                f"  baseline {BOROUGH_NAMES[borough]} {dataset}: {sum(counts.values())} records, "
                f"{len(counts)} labels, matrix {sum(len(v) for v in matrix.values())} zip-label cells"
            )
        baselines[borough] = {"housing_units": None, "datasets": datasets}
    return baselines, matrices


if __name__ == "__main__":
    sys.exit(main())
