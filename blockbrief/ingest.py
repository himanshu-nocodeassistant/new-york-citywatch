"""Idempotent snapshot writer: upsert records + atomic manifest writes.

Backs the Day 6 eval-block ingestion script. Records merge into a JSONL
snapshot keyed by (dataset, row_id), so re-pulling an inclusive cutoff day
is idempotent. All writes go through a temp file in the target directory
followed by an atomic rename, so a failed run never leaves a half-written
snapshot or manifest (no partial state for the reader to observe).
"""

from __future__ import annotations

import json
import os
import pathlib
import tempfile
from collections import Counter


def upsert_records(path: str | os.PathLike, records: list[dict]) -> None:
    """Merge ``records`` into the JSONL snapshot at ``path``, keyed by (dataset, row_id)."""
    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    merged = _load_records(target)
    for record in records:
        merged[(record["dataset"], record["row_id"])] = record
    lines = [
        json.dumps(record, sort_keys=True)
        for record in sorted(merged.values(), key=lambda r: (r["dataset"], r["row_id"]))
    ]
    text = "\n".join(lines) + ("\n" if lines else "")
    _atomic_write_text(target, text)


def write_manifest(path: str | os.PathLike, manifest: dict) -> None:
    """Write a snapshot manifest JSON atomically."""
    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(target, json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def read_records(path: str | os.PathLike) -> list[dict]:
    """Read a JSONL snapshot back as a list of canonical records."""
    return sorted(_load_records(pathlib.Path(path)).values(), key=lambda r: (r["dataset"], r["row_id"]))


def compute_baselines(
    records: list[dict],
    window_months: int = 12,
    snapshot_date: str | None = None,
    housing_units: dict | None = None,
) -> dict:
    """Aggregate per-borough dataset/label totals from fetched records.

    Day 6 writer behavior (PRD section 0 gap close-out): baselines come from
    records the writer is given (pass full-borough pulls via the ingestion
    script's ``--baseline-records`` for real numbers) and every manifest is
    stamped with the window's coverage dates so period drift is detectable.
    Records with missing dates count in totals but never in the window; the
    partial snapshot month is excluded (same semantics as the Stats Engine).
    """
    housing_units = housing_units or {}
    dated = [r for r in records if r.get("created_date")]
    end = _latest_completed_month(snapshot_date or max((r["created_date"] for r in dated), default=""))
    start = _shift_month_start(end, -window_months)
    in_window = [r for r in dated if start <= r["created_date"] < end]

    baselines = {
        "window_months": window_months,
        "coverage_start": start,
        "coverage_end": end,
    }
    if dated:
        baselines["coverage_first_record"] = min(r["created_date"] for r in dated)
        baselines["coverage_last_record"] = max(r["created_date"] for r in dated)

    boroughs = sorted({r["community_district"][:2] for r in records if r.get("community_district")})
    for borough in boroughs:
        borough_records = [r for r in in_window if r.get("community_district", "").startswith(borough)]
        datasets = {}
        for dataset in sorted({r["dataset"] for r in borough_records}):
            dataset_records = [r for r in borough_records if r["dataset"] == dataset]
            by_label = Counter(r["label"] for r in dataset_records if r.get("label"))
            datasets[dataset] = {"total": len(dataset_records), "by_label": dict(by_label)}
        baselines[borough] = {"housing_units": housing_units.get(borough), "datasets": datasets}
    return baselines


def build_manifest(
    *,
    snapshot_date: str,
    version: str,
    model_version: str,
    source_files: list[str],
    place: dict,
    baselines: dict,
    bbox: tuple | None = None,
) -> dict:
    """Assemble a snapshot manifest with the Day 6 writer's stamped baselines."""
    place_entry = {"housing_units": place.get("housing_units"), "bbox": bbox}
    if place.get("zip_benchmarks"):
        place_entry["zip_benchmarks"] = place["zip_benchmarks"]
    return {
        "snapshot_date": snapshot_date,
        "version": version,
        "model_version": model_version,
        "source_files": source_files,
        "place": place_entry,
        "baselines": baselines,
    }


def zip_benchmarks(
    label_counts: dict,
    matrices: dict,
    borough: str,
    zip_code: str,
) -> dict:
    """Per-label ZIP benchmarks vs the borough (rank, percentile, borough share).

    ``matrices`` maps dataset -> zip -> {label: count} for the borough window
    (fetched server-side; see gateway.fetch_aggregate_rows). Gives the end user
    the "is this high or low?" context the PRD's baseline lift was meant to
    provide: how this ZIP ranks among the borough's ZIPs for each label, and
    what share of the borough's volume the label accounts for.
    """
    zip_total_by_label: dict[str, int] = {}
    borough_zip_counts: dict[str, dict[str, int]] = {}
    for dataset_matrix in matrices.values():
        for zip_, labels in dataset_matrix.items():
            for label, count in labels.items():
                zip_total_by_label[label] = zip_total_by_label.get(label, 0) + count
                borough_zip_counts.setdefault(label, {})[zip_] = (
                    borough_zip_counts.get(label, {}).get(zip_, 0) + count
                )

    benchmarks = {"zip_code": zip_code, "borough": borough, "labels": {}}
    for label, count in sorted(label_counts.items(), key=lambda item: -item[1]):
        entry = {"zip_count": count}
        borough_counts = borough_zip_counts.get(label)
        if borough_counts:
            above = sum(1 for other in borough_counts.values() if other > count)
            entry["zip_rank"] = above + 1
            entry["zip_total"] = len(borough_counts)
            entry["percentile"] = round(entry["zip_rank"] / len(borough_counts), 3)
            borough_total = sum(borough_counts.values())
            entry["borough_total"] = borough_total
            entry["borough_share"] = round(count / borough_total, 4)
        else:
            entry.update({"zip_rank": None, "zip_total": None, "percentile": None, "borough_total": None, "borough_share": None})
        benchmarks["labels"][label] = entry
    return benchmarks


def _load_records(path: pathlib.Path) -> dict:
    if not path.exists():
        return {}
    records = {}
    for line in path.read_text().splitlines():
        if line.strip():
            record = json.loads(line)
            records[(record["dataset"], record["row_id"])] = record
    return records


def _atomic_write_text(target: pathlib.Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=target.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _latest_completed_month(date: str) -> str:
    """First day of the month containing ``date`` (the window end, exclusive)."""
    if not date:
        return ""
    return f"{date[:4]}-{date[5:7]}-01"


def _shift_month_start(month_start: str, delta_months: int) -> str:
    year, month = (int(part) for part in month_start.split("-")[:2])
    month += delta_months
    while month <= 0:
        month += 12
        year -= 1
    while month > 12:
        month -= 12
        year += 1
    return f"{year:04d}-{month:02d}-01"
