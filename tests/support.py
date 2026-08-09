"""Test support: fixture loading and a pinned LLM double.

Mocks live at system boundaries only (see PRD section 15): the LLM API is the
boundary this fake stands in for. Fixture snapshots are real files under
fixtures/, not mocks of internal modules.
"""

from __future__ import annotations

import json
import pathlib
import re

from blockbrief.brief import PlaceKey

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_records(rel_path: str) -> list[dict]:
    path = ROOT / rel_path
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def rich_place() -> PlaceKey:
    # Park Slope, Brooklyn is community district 6 (verified against public
    # NYC sources); the Day 3 resolver rejects the old fictional BK08.
    return PlaceKey(zip_code="11217", community_district="BK06")


def quiet_place() -> PlaceKey:
    return PlaceKey(zip_code="10001", community_district="MN04")


RICH_COMPOSE = {
    "summary": "Recurring heat and hot water complaints, matching housing-code violations, and a new demolition permit point to building-level disrepair on this block.",
    "snapshot_refs": [
        {
            "dataset": "311",
            "row_id": "311-1",
            "url": "https://data.cityofnewyork.us/d/erm2-nwe9/311-1",
            "snippet": "Heat and hot water not working in apartment building",
            "date": "2026-06-01",
        },
        {
            "dataset": "DOB",
            "row_id": "DOB-2",
            "url": "https://data.cityofnewyork.us/d/ipu4-2q9a/DOB-2",
            "snippet": "Demolition permit for vacant building",
            "date": "2026-06-12",
        },
    ],
    "findings": [
        {
            "claim": "Heat and hot water complaints recurred through spring 2026, with five complaints in six months.",
            "evidence_refs": [
                {
                    "dataset": "311",
                    "row_id": "311-1",
                    "url": "https://data.cityofnewyork.us/d/erm2-nwe9/311-1",
                    "snippet": "Heat and hot water not working in apartment building",
                    "date": "2026-06-01",
                },
                {
                    "dataset": "HPD",
                    "row_id": "HPD-1",
                    "url": "https://data.cityofnewyork.us/d/wvxf-dwi5/HPD-1",
                    "snippet": "Heat and hot water violation issued after inspection",
                    "date": "2026-05-02",
                },
            ],
            "confidence": "Strong",
            "timeframe": "Jan-Jun 2026",
        },
        {
            "claim": "Rodent complaints were reported twice in spring 2026.",
            "evidence_refs": [
                {
                    "dataset": "311",
                    "row_id": "311-6",
                    "url": "https://data.cityofnewyork.us/d/erm2-nwe9/311-6",
                    "snippet": "Rat sightings in the rear yard and basement",
                    "date": "2026-05-20",
                }
            ],
            "confidence": "Moderate",
            "timeframe": "Mar-May 2026",
        },
        {
            "claim": "A demolition permit was issued for a vacant building in June 2026.",
            "evidence_refs": [
                {
                    "dataset": "DOB",
                    "row_id": "DOB-2",
                    "url": "https://data.cityofnewyork.us/d/ipu4-2q9a/DOB-2",
                    "snippet": "Demolition permit for vacant building",
                    "date": "2026-06-12",
                }
            ],
            "confidence": "Moderate",
            "timeframe": "Jun 2026",
        },
        {
            "claim": "Housing code violations include heat and moisture issues across multiple units.",
            "evidence_refs": [
                {
                    "dataset": "HPD",
                    "row_id": "HPD-1",
                    "url": "https://data.cityofnewyork.us/d/wvxf-dwi5/HPD-1",
                    "snippet": "Heat and hot water violation issued after inspection",
                    "date": "2026-05-02",
                },
                {
                    "dataset": "HPD",
                    "row_id": "HPD-2",
                    "url": "https://data.cityofnewyork.us/d/wvxf-dwi5/HPD-2",
                    "snippet": "Mold and water leakage violation in dwelling unit",
                    "date": "2026-04-11",
                },
            ],
            "confidence": "Moderate",
            "timeframe": "Apr-May 2026",
        },
    ],
    "caveats": ["Complaints reflect who complains, not who suffers; 311 volume is not ground truth."],
}


QUIET_COMPOSE = {
    "summary": "Very little data exists for this block in the snapshot, so no confident findings are warranted.",
    "snapshot_refs": [
        {
            "dataset": "311",
            "row_id": "311-Q1",
            "url": "https://data.cityofnewyork.us/d/erm2-nwe9/311-Q1",
            "snippet": "Loud music from neighboring unit",
            "date": "2026-06-02",
        }
    ],
    "findings": [],
    "caveats": [
        "Fewer than five records are available for this block in the snapshot, so no confident findings are warranted.",
        "Complaints reflect who complains, not who suffers; 311 volume is not ground truth.",
    ],
}


SPANNING_COMPOSE = {
    "summary": "The Upper West Side side of ZIP 10025 shows a heat complaint and an alteration permit; the Morningside Heights side is excluded from this brief.",
    "snapshot_refs": [
        {
            "dataset": "311",
            "row_id": "311-S1",
            "url": "https://data.cityofnewyork.us/d/erm2-nwe9/311-S1",
            "snippet": "Heat and hot water not working in apartment building",
            "date": "2026-05-10",
        }
    ],
    "findings": [
        {
            "claim": "A heat complaint was reported on the Upper West Side side of ZIP 10025 in May 2026.",
            "evidence_refs": [
                {
                    "dataset": "311",
                    "row_id": "311-S1",
                    "url": "https://data.cityofnewyork.us/d/erm2-nwe9/311-S1",
                    "snippet": "Heat and hot water not working in apartment building",
                    "date": "2026-05-10",
                }
            ],
            "confidence": "Moderate",
            "timeframe": "May 2026",
        },
        {
            "claim": "Rodent complaints occurred on the Morningside Heights side of ZIP 10025.",
            "evidence_refs": [
                {
                    "dataset": "311",
                    "row_id": "311-S2",
                    "url": "https://data.cityofnewyork.us/d/erm2-nwe9/311-S2",
                    "snippet": "Rat sightings in the rear yard and basement",
                    "date": "2026-06-01",
                }
            ],
            "confidence": "Moderate",
            "timeframe": "Jun 2026",
        },
    ],
    "caveats": [],
}


# Hand-checked expectations for the rich/quiet fixture blocks: counted by hand
# from the fixture rows (13 rich / 2 quiet) and worked baseline arithmetic on
# paper (borough share = 1000/100000 = 1%, expected = borough total * 0.01,
# lift = actual / expected rounded to 2 dp). Never recomputed by the code under
# test (no tautological tests).
RICH_STATS = {
    "total_records": 13,
    "by_dataset": {"311": 8, "DOB": 2, "HPD": 3},
    "by_label": {
        "HEAT/HOT WATER": 5,
        "RODENT": 2,
        "NOISE": 1,
        "HEAT/HOT WATER VIOLATION": 1,
        "MOLD VIOLATION": 1,
        "SELF-CLOSING DOOR VIOLATION": 1,
        "ALTERATION PERMIT": 1,
        "DEMOLITION PERMIT": 1,
    },
    "complaints": 8,
    "permits": 2,
    "violations": 3,
    "windows": {
        "3m": {
            "total": 8,
            "by_dataset": {"311": 4, "DOB": 2, "HPD": 2},
            "complaints": 4,
            "permits": 2,
            "violations": 2,
            "by_label": {
                "HEAT/HOT WATER": 2,
                "RODENT": 1,
                "NOISE": 1,
                "HEAT/HOT WATER VIOLATION": 1,
                "MOLD VIOLATION": 1,
                "ALTERATION PERMIT": 1,
                "DEMOLITION PERMIT": 1,
            },
        },
        "6m": {
            "total": 13,
            "by_dataset": {"311": 8, "DOB": 2, "HPD": 3},
            "complaints": 8,
            "permits": 2,
            "violations": 3,
            "by_label": {
                "HEAT/HOT WATER": 5,
                "RODENT": 2,
                "NOISE": 1,
                "HEAT/HOT WATER VIOLATION": 1,
                "MOLD VIOLATION": 1,
                "SELF-CLOSING DOOR VIOLATION": 1,
                "ALTERATION PERMIT": 1,
                "DEMOLITION PERMIT": 1,
            },
        },
        "12m": {
            "total": 13,
            "by_dataset": {"311": 8, "DOB": 2, "HPD": 3},
            "complaints": 8,
            "permits": 2,
            "violations": 3,
            "by_label": {
                "HEAT/HOT WATER": 5,
                "RODENT": 2,
                "NOISE": 1,
                "HEAT/HOT WATER VIOLATION": 1,
                "MOLD VIOLATION": 1,
                "SELF-CLOSING DOOR VIOLATION": 1,
                "ALTERATION PERMIT": 1,
                "DEMOLITION PERMIT": 1,
            },
        },
        "previous_12m": {"total": 0, "by_dataset": {}, "complaints": 0, "permits": 0, "violations": 0, "by_label": {}},
    },
    "monthly_trend": [
        {"month": "2026-01", "total": 1},
        {"month": "2026-02", "total": 2},
        {"month": "2026-03", "total": 2},
        {"month": "2026-04", "total": 2},
        {"month": "2026-05", "total": 3},
        {"month": "2026-06", "total": 3},
    ],
    "baseline": {
        "borough": "BK",
        "place_units": 1000,
        "borough_units": 100000,
        "by_dataset": {
            "311": {"expected": 12.0, "actual": 8, "lift": 0.67},
            "DOB": {"expected": 2.5, "actual": 2, "lift": 0.8},
            "HPD": {"expected": 4.0, "actual": 3, "lift": 0.75},
        },
        "by_label": {
            "311:HEAT/HOT WATER": {"expected": 2.4, "actual": 5, "lift": 2.08},
            "311:RODENT": {"expected": 2.0, "actual": 2, "lift": 1.0},
            "311:NOISE": {"expected": 4.8, "actual": 1, "lift": 0.21},
            "HPD:HEAT/HOT WATER VIOLATION": {"expected": 0.8, "actual": 1, "lift": 1.25},
            "HPD:MOLD VIOLATION": {"expected": 1.2, "actual": 1, "lift": 0.83},
            "HPD:SELF-CLOSING DOOR VIOLATION": {"expected": 0.6, "actual": 1, "lift": 1.67},
            "DOB:ALTERATION PERMIT": {"expected": 0.8, "actual": 1, "lift": 1.25},
            "DOB:DEMOLITION PERMIT": {"expected": 0.1, "actual": 1, "lift": 10.0},
        },
    },
}


QUIET_STATS = {
    "total_records": 2,
    "by_dataset": {"311": 1, "DOB": 1},
    "by_label": {"NOISE": 1, "ALTERATION PERMIT": 1},
    "complaints": 1,
    "permits": 1,
    "violations": 0,
    "windows": {
        "3m": {
            "total": 2,
            "by_dataset": {"311": 1, "DOB": 1},
            "complaints": 1,
            "permits": 1,
            "violations": 0,
            "by_label": {"NOISE": 1, "ALTERATION PERMIT": 1},
        },
        "6m": {
            "total": 2,
            "by_dataset": {"311": 1, "DOB": 1},
            "complaints": 1,
            "permits": 1,
            "violations": 0,
            "by_label": {"NOISE": 1, "ALTERATION PERMIT": 1},
        },
        "12m": {
            "total": 2,
            "by_dataset": {"311": 1, "DOB": 1},
            "complaints": 1,
            "permits": 1,
            "violations": 0,
            "by_label": {"NOISE": 1, "ALTERATION PERMIT": 1},
        },
        "previous_12m": {"total": 0, "by_dataset": {}, "complaints": 0, "permits": 0, "violations": 0, "by_label": {}},
    },
    "monthly_trend": [
        {"month": "2026-01", "total": 0},
        {"month": "2026-02", "total": 0},
        {"month": "2026-03", "total": 0},
        {"month": "2026-04", "total": 1},
        {"month": "2026-05", "total": 0},
        {"month": "2026-06", "total": 1},
    ],
    "baseline": {
        "borough": "MN",
        "place_units": 1000,
        "borough_units": 100000,
        "by_dataset": {
            "311": {"expected": 80.0, "actual": 1, "lift": 0.01},
            "DOB": {"expected": 15.0, "actual": 1, "lift": 0.07},
            "HPD": {"expected": 40.0, "actual": 0, "lift": 0.0},
        },
        "by_label": {
            "311:NOISE": {"expected": 24.0, "actual": 1, "lift": 0.04},
            "DOB:ALTERATION PERMIT": {"expected": 5.0, "actual": 1, "lift": 0.2},
        },
    },
}


class FakeLlm:
    """Pinned double for the LLM API boundary (mock at system boundaries only)."""

    def __init__(self, compose_response: dict | None = None, judge_status: str | None = "supported"):
        self.compose_response = compose_response if compose_response is not None else QUIET_COMPOSE
        self.judge_status = judge_status
        self.compose_calls = 0
        self.judge_calls = 0
        self.last_context = None

    def compose_brief(self, context: dict) -> dict:
        self.compose_calls += 1
        self.last_context = context
        return self.compose_response

    def judge_entailment(self, finding: dict) -> dict:
        self.judge_calls += 1
        if self.judge_status is None:
            return {}
        return {"status": self.judge_status}


class FixtureSocrata:
    """Socrata API boundary double: one raw fixture file per endpoint.

    Mimics SODA behavior: applies the ``$where`` clause (date >= and
    equality filters the gateway generates), paginates with
    $limit/$offset over the stable file order, and records every request so
    tests can assert what the gateway asked the API to do.
    """

    def __init__(self):
        self.requests = []

    def get_json(self, url: str, params: dict) -> list[dict]:
        self.requests.append({"url": url, "params": dict(params)})
        dataset_id = url.rsplit("/", 1)[-1].split(".json")[0]
        rows = json.loads((ROOT / "fixtures" / "socrata" / f"{dataset_id}.json").read_text())
        where = params.get("$where", "")
        rows = [row for row in rows if _matches_where(row, where)]
        order = params.get("$order")
        if order:
            fields = [field.strip() for field in order.split(",")]
            rows = sorted(rows, key=lambda row: tuple(str(row.get(field) or "") for field in fields))
        if "$group" in params:
            return _group_rows(params.get("$select", ""), params["$group"], rows)
        limit = int(params.get("$limit", 1000))
        offset = int(params.get("$offset", 0))
        return rows[offset : offset + limit]


def _matches_where(row: dict, where: str) -> bool:
    """Apply the simple clauses the gateway generates: >=, <, and equality."""
    for field, operator, value in re.findall(r"(\w+)\s*(>=|=|<)\s*'([^']*)'", where or ""):
        actual = row.get(field)
        if actual is None:
            return False
        if operator == ">=":
            if not (str(actual) >= value):
                return False
        elif operator == "<":
            if not (str(actual) < value):
                return False
        elif operator == "=":
            if not (str(actual) == value):
                return False
    return True


def _group_rows(select: str, group: str, rows: list[dict]) -> list[dict]:
    """Simulate SODA ``$select=<field>,count(*)`` + ``$group=<field>``."""
    group_fields = [field.strip() for field in group.split(",") if field.strip()]
    buckets: dict[tuple, int] = {}
    for row in rows:
        key = tuple(row.get(field) for field in group_fields)
        buckets[key] = buckets.get(key, 0) + 1
    out = []
    for key, count in sorted(buckets.items(), key=lambda item: str(item[0])):
        entry = dict(zip(group_fields, key))
        entry["count"] = count
        out.append(entry)
    return out


class FlakySocrata:
    """Boundary double: raises on the first N calls, then delegates to an inner transport."""

    def __init__(self, inner, status: int = 429, times: int = 1, connection_error: bool = False):
        self.inner = inner
        self.status = status
        self.times = times
        self.connection_error = connection_error
        self.calls = 0

    def get_json(self, url: str, params: dict) -> list[dict]:
        self.calls += 1
        if self.calls <= self.times:
            if self.connection_error:
                raise ConnectionError("network down")
            from blockbrief.gateway import SocrataHTTPError

            raise SocrataHTTPError(self.status, "rate limited")
        return self.inner.get_json(url, params)


class DedupeSocrata:
    """Emulates an unstable server that returns overlapping pages across requests."""

    def __init__(self, rows: list[dict]):
        self.rows = rows
        self.calls = 0

    def get_json(self, url: str, params: dict) -> list[dict]:
        self.calls += 1
        if self.calls == 1:
            return self.rows[:2]
        return self.rows[1:]
