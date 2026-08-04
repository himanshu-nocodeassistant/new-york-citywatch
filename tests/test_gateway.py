"""Data Gateway seam: fetch(dataset, filters) -> normalized records.

The Socrata API is a system boundary (mocking policy in PRD section 15), so
tests drive the gateway through a fixture transport backed by one raw
response file per endpoint under fixtures/socrata/.
"""

import unittest

from blockbrief import gateway
from tests.support import FixtureSocrata

CANONICAL_KEYS = {
    "dataset",
    "row_id",
    "url",
    "zip_code",
    "community_district",
    "record_type",
    "label",
    "description",
    "created_date",
}


class GatewayFetchTests(unittest.TestCase):
    def setUp(self):
        self.socrata = FixtureSocrata()

    def test_fetch_311_normalizes_records_with_stable_row_ids_and_source_urls(self):
        records = gateway.fetch("311", transport=self.socrata)

        self.assertTrue(records)
        self.assertTrue(
            all(r["dataset"] == "311" and r["row_id"] and "erm2-nwe9" in r["url"] for r in records)
        )

    def test_fetch_311_normalizes_community_district_from_raw_board(self):
        record = gateway.fetch("311", transport=self.socrata)[0]

        self.assertEqual(record["community_district"], "BK08")

    def test_fetch_applies_incremental_sync_by_created_date(self):
        records = gateway.fetch("311", {"since": "2026-05-01"}, transport=self.socrata)

        self.assertEqual(len(records), 1)
        self.assertTrue(all(r["created_date"] >= "2026-05-01" for r in records))

    def test_incremental_sync_is_pushed_to_socrata_soql(self):
        gateway.fetch("311", {"since": "2026-05-01"}, transport=self.socrata)

        self.assertIn("created_date >= '2026-05-01T00:00:00'", self.socrata.requests[0]["params"]["$where"])

    def test_fetch_dob_normalizes_permit_records(self):
        records = gateway.fetch("DOB", transport=self.socrata)

        self.assertTrue(records)
        self.assertTrue(all(r["record_type"] == "permit" and "ipu4-2q9a" in r["url"] for r in records))

    def test_fetch_dob_normalizes_mm_dd_yyyy_issuance_date_to_iso(self):
        record = gateway.fetch("DOB", transport=self.socrata)[0]

        self.assertEqual(record["created_date"], "2026-06-12")

    def test_fetch_dob_syncs_by_dobrundate_in_soql(self):
        gateway.fetch("DOB", {"since": "2026-08-01"}, transport=self.socrata)

        self.assertIn("dobrundate >= '2026-08-01T00:00:00'", self.socrata.requests[0]["params"]["$where"])

    def test_fetch_hpd_normalizes_violation_records(self):
        records = gateway.fetch("HPD", transport=self.socrata)

        self.assertTrue(records)
        self.assertTrue(all(r["record_type"] == "violation" and "wvxf-dwi5" in r["url"] for r in records))

    def test_fetch_paginates_until_all_rows_are_returned(self):
        records = gateway.fetch("311", transport=self.socrata, page_size=2)

        self.assertEqual(len(records), 3)
        self.assertEqual(len({r["row_id"] for r in records}), 3)

    def test_every_normalized_record_matches_canonical_schema(self):
        for dataset in ("311", "DOB", "HPD"):
            for record in gateway.fetch(dataset, transport=self.socrata):
                self.assertEqual(set(record), CANONICAL_KEYS)

    def test_unknown_dataset_raises(self):
        with self.assertRaises(KeyError):
            gateway.fetch("NYPD", transport=self.socrata)
