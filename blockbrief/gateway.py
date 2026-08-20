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
import os
import pathlib
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from datetime import datetime

BASE_URL = "https://data.cityofnewyork.us/resource"

DATASETS = {
    "311": {
        "id": "erm2-nwe9",
        "record_type": "complaint",
        "date_field": "created_date",
        "order_fields": ("unique_key",),
        "fetch_fields": ("unique_key", "created_date", "incident_zip", "community_board", "complaint_type", "descriptor"),
    },
    # DOB reality: issuance_date is stale, mixed-format text (ends ~2020);
    # dobrundate is the only reliable ISO date and reflects the daily
    # open-data run. That makes DOB effectively a bounded subset re-pull
    # (zip-filtered), not a true incremental sync.
    "DOB": {
        "id": "ipu4-2q9a",
        "record_type": "permit",
        "date_field": "dobrundate",
        "order_fields": ("job__", "permit_sequence__"),
        "fetch_fields": ("job__", "permit_sequence__", "permit_type", "permit_subtype", "job_type", "issuance_date", "dobrundate", "zip_code", "community_board"),
    },
    "HPD": {
        "id": "wvxf-dwi5",
        "record_type": "violation",
        "date_field": "approveddate",
        "order_fields": ("violationid",),
        "fetch_fields": ("violationid", "class", "novdescription", "approveddate", "zip", "boro", "communityboard"),
    },
}

ZIP_FIELDS = {"311": "incident_zip", "DOB": "zip_code", "HPD": "zip"}
BOROUGH_FIELDS = {"311": "borough", "DOB": "borough", "HPD": "boro"}
LABEL_FIELDS = {"311": "complaint_type", "DOB": "permit_type", "HPD": "class"}

BOROUGH_NAME_TO_ABBR = {
    "MANHATTAN": "MN",
    "BRONX": "BX",
    "BROOKLYN": "BK",
    "QUEENS": "QN",
    "STATEN ISLAND": "SI",
}

BOROUGH_CODE_TO_ABBR = {"1": "MN", "2": "BX", "3": "BK", "4": "QN", "5": "SI"}

DEFAULT_PAGE_SIZE = 1000
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 3
APP_TOKEN_ENV = "SOCRATA_APP_TOKEN"


class SocrataHTTPError(Exception):
    """Socrata returned an HTTP error status (>= 400)."""

    def __init__(self, status: int, body: str = "", retry_after: int | None = None):
        super().__init__(f"Socrata HTTP {status}: {body[:200]}")
        self.status = status
        self.body = body
        self.retry_after = retry_after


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


def fetch(dataset: str, filters: dict | None = None, transport=None, app_token: str | None = None, page_size: int = DEFAULT_PAGE_SIZE, _sleep=time.sleep) -> list[dict]:
    """Fetch and normalize records for a Socrata dataset.

    ``filters`` currently supports:
      - ``since``: ISO date lower bound (inclusive) on the dataset's
        created-date column — the incremental sync cutoff;
      - ``until``: ISO date upper bound (exclusive) on the same column —
        the eval-block window end;
      - ``zip``: exact ZIP filter, pushed into the SoQL ``$where`` clause.
      - ``borough``: exact borough-name filter (e.g. ``BROOKLYN``).

    The cutoff day is inclusive so a re-run re-fetches that day's rows and is
    idempotent under upsert semantics. **Bound your pulls**: combine ``zip``
    and ``since`` for eval-block ingestion — full date-window scans of the
    311/DOB tables are slow on the live API, while zip-bounded windows are
    small. Transient failures (429/5xx/connection) are retried with backoff,
    honoring ``Retry-After`` when the server sends it; ``_sleep`` is a test
    hook so retry delays never stall the suite.
    """
    spec = _spec(dataset)
    filters = dict(filters or {})
    since = filters.pop("since", None)
    until = filters.pop("until", None)
    where = _where_clause(dataset, spec, filters, since, until)
    transport = transport or SocrataTransport(app_token=app_token)
    raw_rows = _fetch_all(transport, spec, where, page_size, sleep=_sleep)
    if since:
        raw_rows = [r for r in raw_rows if _date_only(r.get(spec["date_field"])) >= _date_only(since)]
    if until:
        raw_rows = [r for r in raw_rows if _date_only(r.get(spec["date_field"])) < _date_only(until)]
    records = [_normalize(dataset, row) for row in raw_rows]
    return records


def fetch_aggregate(
    dataset: str,
    filters: dict | None = None,
    transport=None,
    app_token: str | None = None,
    _sleep=time.sleep,
) -> dict:
    """Count records per canonical label for a window/borough, server-side.

    Uses SODA ``$select=<label_field>,count(*)`` + ``$group=<label_field>`` so
    only the grouped counts cross the wire (hundreds of rows instead of a full
    borough window) — this is how the Day 6 writer computes real borough
    baselines at ingest. Keys are the canonical labels ``_normalize`` produces
    (HPD classes map to ``CLASS X VIOLATION``). Supports the same filters as
    :func:`fetch`, plus ``borough`` and ``until``.
    """
    spec = _spec(dataset)
    filters = dict(filters or {})
    since = filters.pop("since", None)
    until = filters.pop("until", None)
    where = _where_clause(dataset, spec, filters, since, until)
    label_field = LABEL_FIELDS[dataset]
    params = {"$select": f"{label_field}, count(*)", "$group": label_field}
    if where:
        params["$where"] = where
    transport = transport or SocrataTransport(app_token=app_token)
    rows = _get_with_retry(transport, f"{BASE_URL}/{spec['id']}.json", params, sleep=_sleep)
    counts: dict[str, int] = {}
    for row in rows:
        value = _text(row.get(label_field))
        if not value:
            continue
        label = _normalize_label(dataset, value)
        counts[label] = counts.get(label, 0) + _count_value(row)
    return counts


def fetch_aggregate_rows(
    dataset: str,
    filters: dict | None = None,
    group_by: tuple[str, ...] = ("incident_zip", "complaint_type"),
    transport=None,
    app_token: str | None = None,
    _sleep=time.sleep,
) -> list[dict]:
    """Server-side grouped counts as raw rows (e.g. ZIP x label matrices).

    Used by the ingestion script to build per-ZIP benchmarks: the response is
    one row per group combination (thousands of rows, not millions), so real
    per-ZIP label comparisons are cheap to compute at ingest.
    """
    spec = _spec(dataset)
    filters = dict(filters or {})
    since = filters.pop("since", None)
    until = filters.pop("until", None)
    where = _where_clause(dataset, spec, filters, since, until)
    select = ", ".join(group_by + ("count(*)",))
    params = {"$select": select, "$group": ", ".join(group_by)}
    if where:
        params["$where"] = where
    transport = transport or SocrataTransport(app_token=app_token)
    return _get_with_retry(transport, f"{BASE_URL}/{spec['id']}.json", params, sleep=_sleep)


def _spec(dataset: str) -> dict:
    if dataset not in DATASETS:
        raise KeyError(f"unknown dataset: {dataset}")
    return DATASETS[dataset]


def _fetch_all(transport, spec: dict, where: str, page_size: int, sleep=time.sleep) -> list[dict]:
    rows: list[dict] = []
    seen = set()
    offset = 0
    while True:
        # Offset pagination is only stable with a deterministic server order:
        # without $order the server's default ordering shifts between requests
        # and pages overlap, so the dedupe guard silently drops rows (caught
        # live on HPD: 3,639 rows in count(*) vs ~2,400 collected). Sorting a
        # bounded (zip-window) query is cheap; unbounded full-table scans were
        # already discouraged.
        params = {
            "$select": ", ".join(spec["fetch_fields"]),
            "$limit": page_size,
            "$offset": offset,
            "$order": ", ".join(spec["order_fields"]),
        }
        if where:
            params["$where"] = where
        page = _get_with_retry(transport, f"{BASE_URL}/{spec['id']}.json", params, sleep=sleep)
        new_rows = [row for row in page if _row_signature(row) not in seen]
        for row in new_rows:
            seen.add(_row_signature(row))
        rows.extend(new_rows)
        if len(page) < page_size:
            break
        if not new_rows:
            # A full page of already-seen rows means offset pagination is not
            # making progress (e.g. the server re-served earlier rows); stop
            # rather than loop forever.
            break
        offset += page_size
    return rows


def _get_with_retry(transport, url: str, params: dict, attempts: int = MAX_ATTEMPTS, sleep=time.sleep) -> list[dict]:
    last_error = None
    for attempt in range(attempts):
        try:
            return transport.get_json(url, params)
        except SocrataHTTPError as exc:
            if exc.status not in RETRYABLE_STATUSES:
                raise
            last_error = exc
        except ConnectionError as exc:
            last_error = exc
        sleep(_retry_delay(attempt, last_error))
    raise last_error


def _retry_delay(attempt: int, error: Exception | None) -> float:
    retry_after = getattr(error, "retry_after", None)
    if retry_after:
        return min(max(retry_after, 1), 60)
    return 2**attempt


def _row_signature(row: dict) -> str:
    """Stable identity for raw rows: Socrata's system :id when present, else the full row."""
    return row.get(":id") or json.dumps(row, sort_keys=True)


def _where_clause(dataset: str, spec: dict, filters: dict, since: str | None = None, until: str | None = None) -> str:
    clauses = []
    if since:
        clauses.append(f"{spec['date_field']} >= '{since}T00:00:00'")
    if until:
        clauses.append(f"{spec['date_field']} < '{until}T00:00:00'")
    zip_code = filters.get("zip")
    if zip_code:
        clauses.append(f"{ZIP_FIELDS[dataset]} = '{zip_code}'")
    borough = filters.get("borough")
    if borough:
        clauses.append(f"{BOROUGH_FIELDS[dataset]} = '{borough}'")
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
        "url": f"https://data.cityofnewyork.us/d/erm2-nwe9/{row_id}",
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
        # Row-view permalinks use the job number; sequences live under the job page.
        "url": f"https://data.cityofnewyork.us/d/ipu4-2q9a/{job}" if job else "",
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
        "url": f"https://data.cityofnewyork.us/d/wvxf-dwi5/{row_id}",
        "zip_code": _text(row.get("zip")),
        "community_district": _cd_from_boro_district(row.get("boro"), row.get("communityboard")),
        "record_type": "violation",
        "label": f"CLASS {violation_class} VIOLATION" if violation_class else "",
        # HPD stores apostrophes as the control character 0x1A in
        # novdescription (e.g. "BUILDING\x1aS ENTRANCE"). Normalize them to a
        # real apostrophe so verbatim snippets the composer copies resolve
        # against the stored row (the verifier compares text exactly).
        "description": _text(row.get("novdescription")).replace("\x1a", "'"),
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


def _normalize_label(dataset: str, value: str) -> str:
    """Aggregate keys must match the labels ``_normalize`` produces per dataset."""
    if dataset == "HPD":
        return f"CLASS {value} VIOLATION" if value else ""
    return value


def _count_value(row: dict) -> int:
    for key, value in row.items():
        if key.lower().startswith("count"):
            try:
                return int(value)
            except (TypeError, ValueError):
                return 0
    return 0


class SocrataTransport:
    """HTTP boundary for the Socrata SODA API.

    Injected as ``transport`` in :func:`fetch`; tests substitute a fixture
    transport so no real network is touched in the test suite.
    """

    def __init__(self, app_token: str | None = None, base_url: str = BASE_URL):
        self.app_token = app_token or os.environ.get(APP_TOKEN_ENV)
        self.base_url = base_url

    def get_json(self, url: str, params: dict) -> list[dict]:
        target = f"{url}?{urllib.parse.urlencode(params)}"
        if shutil.which("curl"):
            return self._curl_json(target)
        return self._urllib_json(target)

    def _curl_json(self, url: str) -> list[dict]:
        command = [
            "curl",
            "-sS",
            "--max-time",
            "60",
            "-D",
            "-",
            "-w",
            "\n%{http_code}",
            "-H",
            "Accept: application/json",
        ]
        if self.app_token:
            command += ["-H", f"X-App-Token: {self.app_token}"]
        command.append(url)
        result = subprocess.run(command, capture_output=True, text=True, timeout=70)
        if result.returncode != 0 or not result.stdout.strip():
            raise ConnectionError(f"Socrata request failed (curl {result.returncode}): {result.stderr.strip()[:200]}")
        headers_text, rest = _split_headers_body(result.stdout)
        body, _, status_text = rest.rpartition("\n")
        status = int(status_text.strip()) if status_text.strip().isdigit() else 0
        if status >= 400:
            raise SocrataHTTPError(status, body.strip(), _retry_after_from(headers_text))
        return json.loads(body)

    def _urllib_json(self, url: str) -> list[dict]:
        request = urllib.request.Request(url, headers=self._headers())
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            raise SocrataHTTPError(
                exc.code,
                exc.read().decode("utf-8", "replace"),
                int(retry_after) if retry_after and retry_after.isdigit() else None,
            ) from exc

    def _headers(self) -> dict:
        headers = {"Accept": "application/json"}
        if self.app_token:
            headers["X-App-Token"] = self.app_token
        return headers


def _retry_after_from(headers_text: str) -> int | None:
    for line in headers_text.splitlines():
        if line.lower().startswith("retry-after:"):
            value = line.split(":", 1)[1].strip()
            return int(value) if value.isdigit() else None
    return None


def _split_headers_body(raw: str) -> tuple[str, str]:
    """Split curl's ``-D -`` output at the blank line, tolerating \r\n or \n endings."""
    for separator in ("\r\n\r\n", "\n\n"):
        if separator in raw:
            headers, _, rest = raw.partition(separator)
            return headers, rest
    return raw, ""
