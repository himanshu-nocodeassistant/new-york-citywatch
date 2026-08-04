"""Data Gateway: loads snapshot manifests and fetches Socrata datasets.

The gateway owns all Socrata quirks (SoQL filters, pagination, app token)
and normalizes raw API rows into the canonical record shape consumed by the
Stats Engine, Retriever, and Verifier:

    dataset, row_id, url, zip_code, community_district, record_type, label,
    description, created_date

The Socrata API is a system boundary: production uses ``SocrataTransport``,
tests inject a fixture transport (see mocking policy in PRD section 15).
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import urllib.parse
import urllib.request
from datetime import datetime

BASE_URL = "https://data.cityofnewyork.us/resource"

DATASETS = {
    "311": {"id": "erm2-nwe9", "record_type": "complaint", "date_field": "created_date"},
    # DOB reality: issuance_date is stale, mixed-format text (ends ~2020);
    # dobrundate is the only reliable ISO date and reflects the daily
    # open-data run. That makes DOB effectively a bounded subset re-pull
    # (zip-filtered), not a true incremental sync.
    "DOB": {"id": "ipu4-2q9a", "record_type": "permit", "date_field": "dobrundate"},
    "HPD": {"id": "wvxf-dwi5", "record_type": "violation", "date_field": "approveddate"},
}

ZIP_FIELDS = {"311": "incident_zip", "DOB": "zip_code", "HPD": "zip"}

BOROUGH_NAME_TO_ABBR = {
    "MANHATTAN": "MN",
    "BRONX": "BX",
    "BROOKLYN": "BK",
    "QUEENS": "QN",
    "STATEN ISLAND": "SI",
}

BOROUGH_CODE_TO_ABBR = {"1": "MN", "2": "BX", "3": "BK", "4": "QN", "5": "SI"}

DEFAULT_PAGE_SIZE = 1000


def load_manifest(manifest_path: str) -> dict:
    return json.loads(pathlib.Path(manifest_path).read_text())


def _resolve(manifest_path: str, source: str) -> pathlib.Path:
    path = pathlib.Path(source)
    if not path.is_absolute():
        path = pathlib.Path(manifest_path).resolve().parent / path
    return path


def load_records(manifest_path: str) -> list[dict]:
    manifest = load_manifest(manifest_path)
    records: list[dict] = []
    for source in manifest["source_files"]:
        with _resolve(manifest_path, source).open() as handle:
            for line in handle:
                line = line.strip()
                if line:
                    records.append(json.loads(line))
    return records


def fetch(dataset: str, filters: dict | None = None, transport=None, app_token: str | None = None, page_size: int = DEFAULT_PAGE_SIZE) -> list[dict]:
    """Fetch and normalize records for a Socrata dataset.

    ``filters`` currently supports:
      - ``since``: ISO date lower bound (inclusive) on the dataset's
        created-date column — the incremental sync cutoff;
      - ``zip``: exact ZIP filter, pushed into the SoQL ``$where`` clause.

    The cutoff day is inclusive so a re-run re-fetches that day's rows and is
    idempotent under upsert semantics.
    """
    spec = _spec(dataset)
    filters = dict(filters or {})
    since = filters.pop("since", None)
    where = _where_clause(dataset, spec, filters, since)
    transport = transport or SocrataTransport(app_token=app_token)
    raw_rows = _fetch_all(transport, spec, where, page_size)
    if since:
        raw_rows = [r for r in raw_rows if _date_only(r.get(spec["date_field"])) >= _date_only(since)]
    records = [_normalize(dataset, row) for row in raw_rows]
    return records


def _spec(dataset: str) -> dict:
    if dataset not in DATASETS:
        raise KeyError(f"unknown dataset: {dataset}")
    return DATASETS[dataset]


def _fetch_all(transport, spec: dict, where: str, page_size: int) -> list[dict]:
    rows: list[dict] = []
    offset = 0
    while True:
        # No $order: sorting the 40M-row 311 table server-side stalls Socrata.
        # The $where cutoff bounds the set; offset pagination over a
        # since-filtered window is stable enough for eval-block pulls.
        params = {"$limit": page_size, "$offset": offset}
        if where:
            params["$where"] = where
        page = transport.get_json(f"{BASE_URL}/{spec['id']}.json", params)
        rows.extend(page)
        if len(page) < page_size:
            break
        offset += page_size
    return rows


def _where_clause(dataset: str, spec: dict, filters: dict, since: str | None) -> str:
    clauses = []
    if since:
        clauses.append(f"{spec['date_field']} >= '{since}T00:00:00'")
    zip_code = filters.get("zip")
    if zip_code:
        clauses.append(f"{ZIP_FIELDS[dataset]} = '{zip_code}'")
    return " AND ".join(clauses)


def _normalize(dataset: str, row: dict) -> dict:
    if dataset == "311":
        return _normalize_311(row)
    if dataset == "DOB":
        return _normalize_dob(row)
    if dataset == "HPD":
        return _normalize_hpd(row)
    raise KeyError(f"unknown dataset: {dataset}")


def _normalize_311(row: dict) -> dict:
    row_id = _text(row.get("unique_key"))
    label = _text(row.get("complaint_type"))
    return {
        "dataset": "311",
        "row_id": row_id,
        "url": f"https://data.cityofnewyork.us/d/erm2-nwe9/1/{row_id}",
        "zip_code": _text(row.get("incident_zip")),
        "community_district": _cd_from_name_district(row.get("community_board")),
        "record_type": "complaint",
        "label": label,
        "description": _text(row.get("descriptor")) or label,
        "created_date": _date_only(row.get("created_date")),
    }


def _normalize_dob(row: dict) -> dict:
    job = _text(row.get("job__"))
    sequence = _text(row.get("permit_sequence__"))
    row_id = f"{job}-{sequence}" if job and sequence else job
    permit_type = _text(row.get("permit_type"))
    subtype = _text(row.get("permit_subtype"))
    return {
        "dataset": "DOB",
        "row_id": row_id,
        "url": f"https://data.cityofnewyork.us/d/ipu4-2q9a/1/{row_id}",
        "zip_code": _text(row.get("zip_code")),
        "community_district": _cd_from_code_district(row.get("community_board")),
        "record_type": "permit",
        "label": permit_type,
        "description": (permit_type + " " + subtype).strip() or _text(row.get("job_type")),
        "created_date": _parse_dob_date(row.get("issuance_date")),
    }


def _normalize_hpd(row: dict) -> dict:
    row_id = _text(row.get("violationid"))
    violation_class = _text(row.get("class"))
    return {
        "dataset": "HPD",
        "row_id": row_id,
        "url": f"https://data.cityofnewyork.us/d/wvxf-dwi5/1/{row_id}",
        "zip_code": _text(row.get("zip")),
        "community_district": _cd_from_boro_district(row.get("boro"), row.get("communityboard")),
        "record_type": "violation",
        "label": f"CLASS {violation_class} VIOLATION" if violation_class else "",
        "description": _text(row.get("novdescription")),
        "created_date": _date_only(row.get("approveddate")),
    }


def _cd_from_name_district(value) -> str:
    """'08 BROOKLYN' -> 'BK08' (311 community_board format)."""
    parts = _text(value).split()
    if len(parts) < 2:
        return ""
    abbr = BOROUGH_NAME_TO_ABBR.get(" ".join(parts[1:]).upper(), "")
    return f"{abbr}{parts[0].zfill(2)}" if abbr else ""


def _cd_from_code_district(value) -> str:
    """'308' -> 'BK08' (DOB community_board: borough code + 2-digit district)."""
    text = _text(value)
    if len(text) < 2:
        return ""
    abbr = BOROUGH_CODE_TO_ABBR.get(text[0], "")
    return f"{abbr}{text[1:].zfill(2)}" if abbr else ""


def _cd_from_boro_district(borough, district) -> str:
    """'BROOKLYN' + '8' -> 'BK08' (HPD boro + communityboard)."""
    abbr = BOROUGH_NAME_TO_ABBR.get(_text(borough).upper(), "")
    return f"{abbr}{_text(district).zfill(2)}" if abbr else ""


def _date_only(value) -> str:
    text = _text(value)
    return text[:10] if text else ""


def _parse_dob_date(value) -> str:
    """issuance_date is text (MM/DD/YYYY or YYYY-MM-DD); normalize to ISO date."""
    text = _text(value)
    for pattern in ("%m/%d/%Y", "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f"):
        try:
            return datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            continue
    return ""


def _text(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


class SocrataTransport:
    """HTTP boundary for the Socrata SODA API.

    Injected as ``transport`` in :func:`fetch`; tests substitute a fixture
    transport so no real network is touched in the test suite.
    """

    def __init__(self, app_token: str | None = None, base_url: str = BASE_URL):
        self.app_token = app_token
        self.base_url = base_url

    def get_json(self, url: str, params: dict) -> list[dict]:
        target = f"{url}?{urllib.parse.urlencode(params)}"
        if shutil.which("curl"):
            return self._curl_json(target)
        return self._urllib_json(target)

    def _curl_json(self, url: str) -> list[dict]:
        command = ["curl", "-sS", "--max-time", "60", "-H", "Accept: application/json"]
        if self.app_token:
            command += ["-H", f"X-App-Token: {self.app_token}"]
        command.append(url)
        result = subprocess.run(command, capture_output=True, text=True, timeout=70)
        if result.returncode != 0 or not result.stdout.strip():
            raise ConnectionError(f"Socrata request failed (curl {result.returncode}): {result.stderr.strip()[:200]}")
        return json.loads(result.stdout)

    def _urllib_json(self, url: str) -> list[dict]:
        request = urllib.request.Request(url, headers=self._headers())
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))

    def _headers(self) -> dict:
        headers = {"Accept": "application/json"}
        if self.app_token:
            headers["X-App-Token"] = self.app_token
        return headers
