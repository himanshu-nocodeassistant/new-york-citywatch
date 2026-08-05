"""Report Renderer seam: render(brief) -> HTML.

Confirmed as a Day 5 seam: the renderer is a pure public interface
(``render(brief) -> HTML`` per PRD section 10) whose job is presentation
guarantees — header metadata, human-readable source links on every finding,
the standing coverage caveat, escaped HTML, and the deterministic
what-changed diff. Tests run against briefs built by ``generate_brief``
wherever possible, and one bare domain brief for renderer-only guarantees.
"""

import unittest

from blockbrief.brief import Brief, EvidenceRef, Finding, PlaceKey
from blockbrief.pipeline import generate_brief
from blockbrief.render import render
from tests.support import RICH_COMPOSE, FakeLlm, rich_place

RICH_MANIFEST = "fixtures/manifests/rich_block.json"


def _bare_brief() -> Brief:
    return Brief(
        place_key=PlaceKey(zip_code="10001", community_district="MN04"),
        snapshot_manifest="2026-07-01",
        summary="Summary here.",
        snapshot_table={"windows": {"12m": {"total": 5}, "previous_12m": {"total": 2}}},
        findings=[],
        caveats=["Something to note."],
        sources=[],
    )


class RenderTests(unittest.TestCase):
    def test_header_includes_place_snapshot_date_and_versions(self):
        brief = generate_brief(rich_place(), RICH_MANIFEST, FakeLlm(compose_response=RICH_COMPOSE))
        html = render(brief)

        self.assertIn("ZIP 11217", html)
        self.assertIn("Brooklyn CD6", html)
        self.assertIn("2026-07-01", html)
        self.assertIn("fixture-rich-2", html)
        self.assertIn("pinned-test-model", html)

    def test_every_finding_emits_human_readable_source_links(self):
        brief = generate_brief(rich_place(), RICH_MANIFEST, FakeLlm(compose_response=RICH_COMPOSE))
        html = render(brief)

        for finding in brief.findings:
            for ref in finding.evidence_refs:
                self.assertIn(f'href="{ref.url}"', html)

    def test_sources_section_lists_every_source(self):
        brief = generate_brief(rich_place(), RICH_MANIFEST, FakeLlm(compose_response=RICH_COMPOSE))
        html = render(brief)

        for ref in brief.sources:
            self.assertIn(f'href="{ref.url}"', html)

    def test_standing_coverage_caveat_is_always_present(self):
        html = render(_bare_brief())

        self.assertIn("who complains", html)

    def test_html_is_escaped(self):
        ref = EvidenceRef(dataset="311", row_id="x", url="https://example.test", snippet="s")
        brief = Brief(
            place_key=PlaceKey(zip_code="10001", community_district="MN04"),
            snapshot_manifest="2026-07-01",
            summary='<script>alert("x")</script>',
            snapshot_table={},
            findings=[Finding(claim="<img src=x onerror=alert(1)>", evidence_refs=[ref], confidence="Moderate")],
            caveats=["<b>bold</b>"],
            sources=[ref],
        )
        html = render(brief)

        self.assertNotIn("<script>", html)
        self.assertNotIn("<img", html)
        self.assertIn("&lt;script&gt;", html)

    def test_what_changed_renders_deterministic_diff(self):
        html = render(_bare_brief())

        self.assertIn("5 vs 2", html)

    def test_zip_benchmarks_render_as_snapshot_rows(self):
        brief = Brief(
            place_key=PlaceKey(zip_code="10001", community_district="MN04"),
            snapshot_manifest="2026-07-01",
            summary="s",
            snapshot_table={
                "total_records": 100,
                "zip_benchmarks": {
                    "labels": {
                        "HEAT/HOT WATER": {"zip_count": 500, "zip_rank": 3, "zip_total": 43, "borough_share": 0.052},
                    }
                },
            },
            findings=[],
            caveats=[],
        )

        html = render(brief)

        self.assertIn("HEAT/HOT WATER vs borough ZIPs", html)
        self.assertIn("500 records", html)
        self.assertIn("5.2% of borough total", html)
        self.assertIn("rank #3 of 43 ZIPs", html)
