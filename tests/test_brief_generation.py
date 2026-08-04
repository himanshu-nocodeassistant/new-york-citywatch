"""Primary seam: generate_brief(place_key, snapshot_manifest) -> Brief.

These tests read like specifications: "given a rich block fixture, the brief
contains only findings whose citations resolve" and "given a quiet block, the
brief contains caveats and no confident findings."
"""

import unittest

from blockbrief.pipeline import generate_brief
from tests.support import QUIET_COMPOSE, RICH_COMPOSE, FakeLlm, load_records, quiet_place, rich_place

RICH_MANIFEST = "fixtures/manifests/rich_block.json"
QUIET_MANIFEST = "fixtures/manifests/quiet_block.json"
RICH_RECORDS = "fixtures/rich_block.jsonl"
QUIET_RECORDS = "fixtures/quiet_block.jsonl"


def _citations_resolve(brief, records_path):
    records = load_records(records_path)
    for finding in brief.findings:
        for ref in finding.evidence_refs:
            if not any(
                r["dataset"] == ref.dataset
                and r["row_id"] == ref.row_id
                and ref.snippet in r["description"]
                for r in records
            ):
                return False
    return True


class RichBlockBriefTests(unittest.TestCase):
    def test_rich_block_yields_verifiable_brief_with_confident_findings(self):
        brief = generate_brief(rich_place(), RICH_MANIFEST, FakeLlm(compose_response=RICH_COMPOSE))

        self.assertGreaterEqual(len(brief.findings), 3)
        self.assertTrue(all(f.confidence in {"Strong", "Moderate"} for f in brief.findings))
        self.assertTrue(_citations_resolve(brief, RICH_RECORDS))
        self.assertTrue(brief.caveats)
        self.assertGreaterEqual(brief.snapshot_table["total_records"], 10)
        self.assertTrue(brief.summary)


class QuietBlockBriefTests(unittest.TestCase):
    def test_quiet_block_yields_caveats_and_no_confident_findings(self):
        brief = generate_brief(quiet_place(), QUIET_MANIFEST, FakeLlm(compose_response=QUIET_COMPOSE))

        self.assertEqual([f for f in brief.findings if f.confidence in {"Strong", "Moderate"}], [])
        self.assertTrue(brief.caveats)
        self.assertTrue(brief.summary)
