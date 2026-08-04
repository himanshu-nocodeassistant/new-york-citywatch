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
            "url": "https://data.cityofnewyork.us/d/erm2-nwe9/1/311-1",
            "snippet": "Heat and hot water not working in apartment building",
            "date": "2026-06-01",
        },
        {
            "dataset": "DOB",
            "row_id": "DOB-2",
            "url": "https://data.cityofnewyork.us/d/ipu4-2q9a/1/DOB-2",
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
                    "url": "https://data.cityofnewyork.us/d/erm2-nwe9/1/311-1",
                    "snippet": "Heat and hot water not working in apartment building",
                    "date": "2026-06-01",
                },
                {
                    "dataset": "HPD",
                    "row_id": "HPD-1",
                    "url": "https://data.cityofnewyork.us/d/wvxf-dwi5/1/HPD-1",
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
                    "url": "https://data.cityofnewyork.us/d/erm2-nwe9/1/311-6",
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
                    "url": "https://data.cityofnewyork.us/d/ipu4-2q9a/1/DOB-2",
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
                    "url": "https://data.cityofnewyork.us/d/wvxf-dwi5/1/HPD-1",
                    "snippet": "Heat and hot water violation issued after inspection",
                    "date": "2026-05-02",
                },
                {
                    "dataset": "HPD",
                    "row_id": "HPD-2",
                    "url": "https://data.cityofnewyork.us/d/wvxf-dwi5/1/HPD-2",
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
            "url": "https://data.cityofnewyork.us/d/erm2-nwe9/1/311-Q1",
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
            "url": "https://data.cityofnewyork.us/d/erm2-nwe9/1/311-S1",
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
                    "url": "https://data.cityofnewyork.us/d/erm2-nwe9/1/311-S1",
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
                    "url": "https://data.cityofnewyork.us/d/erm2-nwe9/1/311-S2",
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
        limit = int(params.get("$limit", 1000))
        offset = int(params.get("$offset", 0))
        return rows[offset : offset + limit]


def _matches_where(row: dict, where: str) -> bool:
    """Apply the simple clauses the gateway generates: ``field >= 'x'`` and ``field = 'y'``."""
    for field, operator, value in re.findall(r"(\w+)\s*(>=|=)\s*'([^']*)'", where or ""):
        actual = row.get(field)
        if actual is None:
            return False
        if operator == ">=":
            if not (str(actual) >= value):
                return False
        elif operator == "=":
            if not (str(actual) == value):
                return False
    return True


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
