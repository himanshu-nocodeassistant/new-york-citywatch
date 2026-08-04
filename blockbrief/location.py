"""Location Resolver: place_key(zip, community_district) -> PlaceKey.

The resolver owns all place-key edge cases (see PRD section 10): it
normalizes input, validates format and borough ranges, and refuses to guess
when a ZIP's community districts are known but the caller's CD does not
match. ZIPs that span multiple community districts (e.g. 10025 -> MN07 +
MN09) produce distinct place keys per CD; records are matched on ZIP + CD
exactly, so one side of a spanning ZIP never leaks into the other.

Reference geography lives in ``location_reference.json`` (pinned, verified
against public NYC sources; see the test seam for provenance). ZIPs not yet
in the table pass through on format validity alone — the resolver errors on
known edge cases rather than guessing, but also never fabricates mappings.
"""

from __future__ import annotations

import json
import pathlib
import re

from blockbrief.brief import PlaceKey

_REFERENCE = json.loads((pathlib.Path(__file__).parent / "location_reference.json").read_text())
_ZIP_RE = re.compile(r"^\d{5}$")
_CD_RE = re.compile(r"^(MN|BX|BK|QN|SI)(\d{2})$")


def place_key(zip_code: str, community_district: str, bbox: tuple | None = None) -> PlaceKey:
    """Build and validate a place key; raise ValueError on ZIP/CD edge cases."""
    zip_code = str(zip_code).strip()
    if not _ZIP_RE.fullmatch(zip_code):
        raise ValueError(f"zip_code must be a 5-digit ZIP, got {zip_code!r}")
    if zip_code[:3] not in _REFERENCE["nyc_zip_prefixes"]:
        raise ValueError(
            f"zip_code {zip_code} is not a New York City ZIP "
            f"(prefix {zip_code[:3]} outside 100-104, 110-114, 116)"
        )

    cd = str(community_district).strip().upper()
    match = _CD_RE.fullmatch(cd)
    if not match:
        raise ValueError(
            f"community_district must be a borough code plus 2-digit district "
            f"(e.g. BK08), got {community_district!r}"
        )
    borough, district = match.group(1), int(match.group(2))
    max_district = _REFERENCE["community_district_max"][borough]
    if not 1 <= district <= max_district:
        raise ValueError(
            f"community district {cd} is out of range for {borough} "
            f"(valid 01-{max_district:02d})"
        )

    known = _REFERENCE["zip_community_districts"].get(zip_code)
    if known is not None and cd not in known:
        raise ValueError(
            f"ZIP {zip_code} maps to community district(s) {sorted(known)}; "
            f"{cd} does not match (error rather than guess)"
        )

    return PlaceKey(zip_code=zip_code, community_district=cd, bbox=bbox)


def records_for(place_key: PlaceKey, records: list[dict]) -> list[dict]:
    """Canonical membership rule: a record belongs to the key iff ZIP and CD match."""
    return [
        r
        for r in records
        if r["zip_code"] == place_key.zip_code and r["community_district"] == place_key.community_district
    ]


def borough_of(place_key: PlaceKey) -> str:
    """'BK06' -> 'BK'; the CD prefix is the borough, so no table lookup."""
    return place_key.community_district[:2]
