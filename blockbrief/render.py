"""Report Renderer: render(brief) -> HTML (PRD sections 10-11).

Pure presentation, no LLM. Guarantees for every report:

- header with neighborhood (ZIP + borough CD), snapshot date, data version,
  and model version (populated from the manifest at brief generation);
- one summary paragraph, the deterministic snapshot table, ranked findings
  with human-readable source links on every citation (the Socrata front-end
  row views carried by each evidence_ref — never raw API JSON), a
  deterministic what-changed diff from the stats windows, caveats, and the
  full sources list;
- the standing coverage caveat is always present, and all content is
  HTML-escaped.
"""

from __future__ import annotations

from html import escape

from blockbrief.brief import Brief

BOROUGH_NAMES = {
    "MN": "Manhattan",
    "BX": "Bronx",
    "BK": "Brooklyn",
    "QN": "Queens",
    "SI": "Staten Island",
}

STANDING_COVERAGE_CAVEAT = "Complaints reflect who complains, not who suffers; 311 volume is not ground truth."

STYLE = """<style>
body{font-family:-apple-system,'Helvetica Neue',Arial,sans-serif;max-width:860px;margin:24px auto;padding:0 16px;color:#1c1c1e;line-height:1.45}
h1{font-size:22px}h2{font-size:17px;margin-top:28px;border-bottom:1px solid #e0e0e0;padding-bottom:4px}
p.meta{color:#666;font-size:13px}
table{border-collapse:collapse;width:100%;margin:8px 0}
th,td{border:1px solid #d0d0d0;padding:6px 10px;text-align:left;font-size:14px;vertical-align:top}
th{background:#f5f5f5}ol,ul{font-size:14px}a{color:#0a5fb4}
</style>"""


def render(brief: Brief) -> str:
    sections = [
        _header(brief),
        _summary(brief),
        _snapshot_table(brief),
        _findings(brief),
        _what_changed(brief),
        _caveats(brief),
        _sources(brief),
    ]
    return "<!doctype html>\n<html><head><meta charset=\"utf-8\">" + STYLE + "\n".join(sections) + "</body></html>"


def _header(brief: Brief) -> str:
    title = f"Block brief — ZIP {escape(brief.place_key.zip_code)} · {_neighborhood(brief.place_key)}"
    meta = f"Snapshot {escape(brief.snapshot_manifest)} · data {escape(brief.snapshot_version)} · model {escape(brief.model_version)}"
    return f"<title>{title}</title></head><body>\n<h1>{title}</h1>\n<p class=\"meta\">{meta}</p>"


def _neighborhood(place_key) -> str:
    cd = place_key.community_district
    borough = BOROUGH_NAMES.get(cd[:2], cd[:2])
    district = str(int(cd[2:])) if cd[2:].isdigit() else cd[2:]
    return f"{borough} CD{district}"


def _summary(brief: Brief) -> str:
    text = escape(brief.summary) if brief.summary else "No summary available."
    return f"<h2>Summary</h2>\n<p>{text}</p>"


def _snapshot_table(brief: Brief) -> str:
    stats = brief.snapshot_table or {}
    rows = []
    if stats.get("total_records") is not None:
        rows.append(("Total records", str(stats["total_records"])))
    window_12m = stats.get("windows", {}).get("12m", {})
    for label, key in (
        ("Complaints (12m)", "complaints"),
        ("Permits (12m)", "permits"),
        ("Violations (12m)", "violations"),
    ):
        if key in window_12m:
            rows.append((label, str(window_12m[key])))
    baseline = stats.get("baseline", {})
    for dataset, entry in sorted(baseline.get("by_dataset", {}).items()):
        lift = entry.get("lift")
        lift_text = "n/a" if lift is None else f"{lift:g}"
        rows.append(
            (f"{dataset} vs borough baseline",
             f"actual {entry.get('actual')}, expected {entry.get('expected')}, lift {lift_text}")
        )
    benchmarks = stats.get("zip_benchmarks", {}).get("labels", {})
    for label, entry in sorted(benchmarks.items(), key=lambda item: -(item[1].get("zip_count") or 0))[:6]:
        if entry.get("zip_rank") is None:
            continue
        rows.append(
            (f"{label} vs borough ZIPs",
             f"{entry['zip_count']} records · {entry['borough_share']:.1%} of borough total · "
             f"rank #{entry['zip_rank']} of {entry['zip_total']} ZIPs")
        )
    if not rows:
        return "<h2>Block snapshot</h2>\n<p>No snapshot data.</p>"
    body = "".join(f"<tr><th>{escape(label)}</th><td>{escape(value)}</td></tr>" for label, value in rows)
    return f"<h2>Block snapshot</h2>\n<table>{body}</table>"


def _findings(brief: Brief) -> str:
    if not brief.findings:
        return "<h2>Findings</h2>\n<p>No findings.</p>"
    items = []
    for index, finding in enumerate(brief.findings, start=1):
        timeframe = f" · {escape(finding.timeframe)}" if finding.timeframe else ""
        refs = "".join(
            f"<li><a href=\"{escape(ref.url)}\">{escape(ref.dataset)} {escape(ref.row_id)}</a></li>"
            for ref in finding.evidence_refs
        )
        items.append(
            f"<li><p><strong>{escape(finding.claim)}</strong> "
            f"<span class=\"confidence\">{escape(finding.confidence)}</span>{timeframe}</p>"
            f"<ul>{refs}</ul></li>"
        )
    return f"<h2>Findings</h2>\n<ol>{''.join(items)}</ol>"


def _what_changed(brief: Brief) -> str:
    windows = (brief.snapshot_table or {}).get("windows", {})
    current = windows.get("12m", {}).get("total")
    previous = windows.get("previous_12m", {}).get("total")
    if current is None or previous is None:
        return "<h2>What changed recently</h2>\n<p>Insufficient data to compare windows.</p>"
    direction = "up" if current > previous else ("down" if current < previous else "unchanged")
    return (
        "<h2>What changed recently</h2>\n"
        f"<p>Total records in the last 12 months: {current} vs {previous} in the "
        f"previous 12 months ({direction}).</p>"
    )


def _caveats(brief: Brief) -> str:
    caveats = list(brief.caveats)
    if not any("who complains" in caveat for caveat in caveats):
        caveats.append(STANDING_COVERAGE_CAVEAT)
    body = "".join(f"<li>{escape(caveat)}</li>" for caveat in caveats)
    return f"<h2>Caveats</h2>\n<ul>{body}</ul>"


def _sources(brief: Brief) -> str:
    if not brief.sources:
        return "<h2>Sources</h2>\n<p>No sources.</p>"
    body = "".join(
        f"<li><a href=\"{escape(ref.url)}\">{escape(ref.dataset)} {escape(ref.row_id)}</a></li>"
        for ref in brief.sources
    )
    return f"<h2>Sources</h2>\n<ul>{body}</ul>"
