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
    result = _build(records, snapshot_date, manifest, borough)
    benchmarks = manifest.get("place", {}).get("zip_benchmarks")
    if benchmarks:
        result["zip_benchmarks"] = benchmarks
    return result


def window_bounds(snapshot_date: str, months: int) -> tuple[str, str]:
    """Completed-month window bounds ``(start, end)`` for a snapshot date."""
    return (_shift_month_start(snapshot_date, -months), _shift_month_start(snapshot_date, 0))


def condense_stats(stats: dict, max_labels: int = 20) -> dict:
    """Structure-preserving trim of the stats table for LLM contexts.

    The full table stays in the rendered report; the composer/judge context
    gets the top ``max_labels`` 12-month labels across windows and the
    baseline table, so real borough baselines (182 labels) don't exhaust the
    token budget. For small sets the output is identical to the input.
    """
    kept = _top_labels(stats.get("windows", {}).get("12m", {}).get("by_label", {}), max_labels)
    condensed = dict(stats)
    condensed["windows"] = {
        name: _trim_window(window, kept)
        for name, window in stats.get("windows", {}).items()
    }
    baseline = stats.get("baseline")
    if baseline:
        condensed["baseline"] = {
            **baseline,
            "by_label": {
                key: value
                for key, value in baseline.get("by_label", {}).items()
                if key.split(":", 1)[1] in kept
            },
        }
    if stats.get("zip_benchmarks"):
        top = sorted(
            stats["zip_benchmarks"]["labels"].items(),
            key=lambda item: -(item[1].get("zip_count") or 0),
        )[:6]
        condensed["zip_benchmarks"] = {
            **stats["zip_benchmarks"],
            "labels": dict(top),
        }
    return condensed


def top_facts(stats: dict, n: int = 6) -> list[dict]:
    """Exact, deterministic facts for the composer: top labels + 12m counts + lift.

    The model tends to round or invent counts; giving it verbatim numbers and
    requiring coverage of the top facts turns finding-writing into copying,
    which the verifier can then check mechanically.
    """
    by_label = stats.get("windows", {}).get("12m", {}).get("by_label", {})
    baseline_by_label = stats.get("baseline", {}).get("by_label", {})
    facts = []
    for label, count in sorted(by_label.items(), key=lambda item: -item[1])[:n]:
        lift = None
        for key, entry in baseline_by_label.items():
            if key.endswith(":" + label) and entry.get("lift") is not None:
                lift = entry["lift"]
                break
        facts.append(
            {
                "label": label,
                "count": count,
                "lift": lift,
                "suggested_claim": f"{label} accounted for {count:,} records in the past 12 months.",
            }
        )
    return facts


def _top_labels(by_label: dict, max_labels: int) -> set[str]:
    ranked = sorted(by_label.items(), key=lambda item: -item[1])[:max_labels]
    return {label for label, _ in ranked}


def _trim_window(window: dict, kept: set[str]) -> dict:
    if not window:
        return window
    return {
        **window,
        "by_label": {
            label: count for label, count in window.get("by_label", {}).items() if label in kept
        },
    }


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
