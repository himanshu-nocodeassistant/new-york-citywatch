"""Stats Engine: deterministic SQL-style aggregates + borough baselines.

No LLM here, ever. ``snapshot_stats(place_key, manifest)`` follows the PRD
interface contract: the engine owns record selection for the place key (via
the Location Resolver), computes calendar-window aggregates (3/6/12 months,
previous 12 months), a monthly trend, and borough-baseline expected counts
and lift. Baselines are pinned aggregates in the snapshot manifest
(12-month borough totals per dataset/label, plus housing-unit denominators),
computed at ingest from full borough data — never from the stored block
subset.

Window semantics: completed calendar months ending at the snapshot date —
the partial snapshot month is excluded from windows and the monthly trend
alike. Records with missing created_date count in totals but never in
windows. Borough share = place housing units / borough housing units;
expected = borough total * share; lift = actual / expected (rounded to
2 dp; None when no baseline exists for a label or the denominator is
unknown).
"""

from __future__ import annotations

from collections import Counter

from blockbrief import gateway, location
from blockbrief.brief import PlaceKey


def snapshot_stats(place_key: PlaceKey, manifest_path: str) -> dict:
    manifest = gateway.load_manifest(manifest_path)
    records = location.records_for(place_key, gateway.load_records(manifest_path))
    snapshot_date = manifest["snapshot_date"]
    borough = location.borough_of(place_key)
    return _build(records, snapshot_date, manifest, borough)


def window_bounds(snapshot_date: str, months: int) -> tuple[str, str]:
    """Completed-month window bounds ``(start, end)`` for a snapshot date."""
    return (_shift_month_start(snapshot_date, -months), _shift_month_start(snapshot_date, 0))


def _build(records: list[dict], snapshot_date: str, manifest: dict, borough: str) -> dict:
    window_3m = _in_window(records, snapshot_date, months=3)
    window_6m = _in_window(records, snapshot_date, months=6)
    window_12m = _in_window(records, snapshot_date, months=12)
    previous_12m = _in_previous_window(records, snapshot_date)
    return {
        "total_records": len(records),
        "by_dataset": _by_dataset(records),
        "by_label": _by_label(records),
        "complaints": _record_type_count(records, "complaint"),
        "permits": _record_type_count(records, "permit"),
        "violations": _record_type_count(records, "violation"),
        "windows": {
            "3m": _window_counts(window_3m),
            "6m": _window_counts(window_6m),
            "12m": _window_counts(window_12m),
            "previous_12m": _window_counts(previous_12m),
        },
        "monthly_trend": _monthly_trend(records, snapshot_date),
        "baseline": _borough_baseline(manifest, borough, window_12m),
    }


def _window_counts(records: list[dict]) -> dict:
    return {
        "total": len(records),
        "by_dataset": _by_dataset(records),
        "complaints": _record_type_count(records, "complaint"),
        "permits": _record_type_count(records, "permit"),
        "violations": _record_type_count(records, "violation"),
        "by_label": _by_label(records),
    }


def _by_dataset(records: list[dict]) -> dict:
    return dict(Counter(r["dataset"] for r in records))


def _by_label(records: list[dict]) -> dict:
    return dict(Counter(r["label"] for r in records))


def _record_type_count(records: list[dict], record_type: str) -> int:
    return sum(1 for r in records if r["record_type"] == record_type)


def _in_window(records: list[dict], snapshot_date: str, months: int) -> list[dict]:
    start = _shift_month_start(snapshot_date, -months)
    end = _shift_month_start(snapshot_date, 0)
    return [r for r in records if start <= r["created_date"] < end]


def _in_previous_window(records: list[dict], snapshot_date: str) -> list[dict]:
    start = _shift_month_start(snapshot_date, -24)
    end = _shift_month_start(snapshot_date, -12)
    return [r for r in records if start <= r["created_date"] < end]


def _shift_month_start(snapshot_date: str, delta_months: int) -> str:
    year, month = (int(part) for part in snapshot_date.split("-")[:2])
    month += delta_months
    while month <= 0:
        month += 12
        year -= 1
    while month > 12:
        month -= 12
        year += 1
    return f"{year:04d}-{month:02d}-01"


def _monthly_trend(records: list[dict], snapshot_date: str) -> list[dict]:
    trend = []
    # Six completed calendar months before the snapshot month (a snapshot
    # dated 2026-07-01 covers Jan-Jun 2026; the partial snapshot month is
    # never reported as a full month).
    for offset in range(6, 0, -1):
        label = _shift_month_start(snapshot_date, -offset)[:7]
        trend.append({"month": label, "total": sum(1 for r in records if r["created_date"][:7] == label)})
    return trend


def _borough_baseline(manifest: dict, borough: str, window_12m: list[dict]) -> dict:
    baselines = manifest.get("baselines") or {}
    if baselines.get("window_months") != 12:
        raise ValueError("snapshot manifest baselines must pin window_months == 12")
    borough_bl = baselines.get(borough)
    if borough_bl is None:
        raise ValueError(f"snapshot manifest has no baseline data for borough {borough}")

    place_units = (manifest.get("place") or {}).get("housing_units")
    borough_units = borough_bl.get("housing_units")
    share = place_units / borough_units if place_units and borough_units else None

    def expected(borough_total):
        return borough_total * share if share is not None else None

    def lift(actual, borough_total):
        exp = expected(borough_total)
        if exp is None or exp == 0:
            return None
        if actual == 0:
            return 0.0
        return round(actual / exp, 2)

    actual_by_dataset = _by_dataset(window_12m)
    by_dataset = {}
    for dataset, spec in borough_bl.get("datasets", {}).items():
        actual = actual_by_dataset.get(dataset, 0)
        by_dataset[dataset] = {
            "expected": expected(spec["total"]),
            "actual": actual,
            "lift": lift(actual, spec["total"]),
        }

    label_counts = Counter((r["dataset"], r["label"]) for r in window_12m)
    by_label = {}
    for (dataset, label), actual in sorted(label_counts.items()):
        label_total = borough_bl.get("datasets", {}).get(dataset, {}).get("by_label", {}).get(label)
        by_label[f"{dataset}:{label}"] = {
            "expected": expected(label_total) if label_total is not None else None,
            "actual": actual,
            "lift": lift(actual, label_total) if label_total is not None else None,
        }

    return {
        "borough": borough,
        "place_units": place_units,
        "borough_units": borough_units,
        "by_dataset": by_dataset,
        "by_label": by_label,
    }
