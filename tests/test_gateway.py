"""Data Gateway seam: fetch(dataset, filters) -> normalized records.

The Socrata API is a system boundary (mocking policy in PRD section 15), so
tests drive the gateway through a fixture transport backed by one raw
response file per endpoint under fixtures/socrata/.
"""

import unittest
from unittest import mock

from blockbrief import gateway
from blockbrief.gateway import SocrataHTTPError
from tests.support import FixtureSocrata
from tests.support import DedupeSocrata, FlakySocrata
from tests.support import ROOT

import json
import pathlib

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
            all(r["dataset"] == "311" and r["row_id"] and r["url"] == f"https://data.cityofnewyork.us/d/erm2-nwe9/{r['row_id']}" for r in records)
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
        self.assertTrue(all(r["record_type"] == "permit" and r["url"] == f"https://data.cityofnewyork.us/d/ipu4-2q9a/{r['row_id'].split('-')[0]}" for r in records))

    def test_fetch_dob_normalizes_mm_dd_yyyy_issuance_date_to_iso(self):
        record = gateway.fetch("DOB", transport=self.socrata)[0]

        self.assertEqual(record["created_date"], "2026-06-12")

    def test_fetch_dob_syncs_by_dobrundate_in_soql(self):
        gateway.fetch("DOB", {"since": "2026-08-01"}, transport=self.socrata)

        self.assertIn("dobrundate >= '2026-08-01T00:00:00'", self.socrata.requests[0]["params"]["$where"])

    def test_fetch_hpd_normalizes_violation_records(self):
        records = gateway.fetch("HPD", transport=self.socrata)

        self.assertTrue(records)
        self.assertTrue(all(r["record_type"] == "violation" and r["url"] == f"https://data.cityofnewyork.us/d/wvxf-dwi5/{r['row_id']}" for r in records))

    def test_normalize_hpd_cleans_control_character_apostrophes(self):
        record = gateway._normalize(
            "HPD",
            {
                "violationid": "19008061",
                "class": "A",
                "novdescription": "POST A PROPER NOTICE AT THE BUILDING\x1aS ENTRANCE",
                "approveddate": "2026-06-16T00:00:00.000",
                "zip": "11217",
                "boro": "BROOKLYN",
                "communityboard": "6",
            },
        )

        self.assertEqual(record["description"], "POST A PROPER NOTICE AT THE BUILDING'S ENTRANCE")
        self.assertNotIn("\x1a", record["description"])

    def test_fetch_paginates_until_all_rows_are_returned(self):
        records = gateway.fetch("311", transport=self.socrata, page_size=2)

        self.assertEqual(len(records), 3)
        self.assertEqual(len({r["row_id"] for r in records}), 3)

    def test_fetch_requests_stable_ordering_for_pagination(self):
        gateway.fetch("HPD", transport=self.socrata, page_size=2)

        self.assertIn("$order", self.socrata.requests[0]["params"])
        self.assertEqual(self.socrata.requests[0]["params"]["$order"], "violationid")

    def test_every_normalized_record_matches_canonical_schema(self):
        for dataset in ("311", "DOB", "HPD"):
            for record in gateway.fetch(dataset, transport=self.socrata):
                self.assertEqual(set(record), CANONICAL_KEYS)

    def test_unknown_dataset_raises(self):
        with self.assertRaises(KeyError):
            gateway.fetch("NYPD", transport=self.socrata)


class GatewayRetryTests(unittest.TestCase):
    def test_fetch_retries_rate_limit_then_succeeds(self):
        socrata = FlakySocrata(FixtureSocrata(), status=429, times=1)

        records = gateway.fetch("311", transport=socrata, _sleep=lambda seconds: None)

        self.assertEqual(len(records), 3)
        self.assertEqual(socrata.calls, 2)

    def test_fetch_gives_up_after_repeated_rate_limits(self):
        socrata = FlakySocrata(FixtureSocrata(), status=429, times=99)

        with self.assertRaises(SocrataHTTPError) as ctx:
            gateway.fetch("311", transport=socrata, _sleep=lambda seconds: None)

        self.assertEqual(ctx.exception.status, 429)
        self.assertEqual(socrata.calls, 3)

    def test_fetch_does_not_retry_non_retryable_status(self):
        socrata = FlakySocrata(FixtureSocrata(), status=400, times=99)

        with self.assertRaises(SocrataHTTPError) as ctx:
            gateway.fetch("311", transport=socrata, _sleep=lambda seconds: None)

        self.assertEqual(ctx.exception.status, 400)
        self.assertEqual(socrata.calls, 1)

    def test_fetch_retries_connection_errors(self):
        socrata = FlakySocrata(FixtureSocrata(), times=1, connection_error=True)

        records = gateway.fetch("311", transport=socrata, _sleep=lambda seconds: None)

        self.assertEqual(len(records), 3)
        self.assertEqual(socrata.calls, 2)

    def test_fetch_deduplicates_rows_returned_twice_across_pages(self):
        raw = json.loads((ROOT / "fixtures" / "socrata" / "erm2-nwe9.json").read_text())
        socrata = DedupeSocrata(raw)

        records = gateway.fetch("311", transport=socrata, page_size=2)

        self.assertEqual(len(records), 3)
        self.assertEqual(len({r["row_id"] for r in records}), 3)


class GatewayBoundingTests(unittest.TestCase):
    def setUp(self):
        self.socrata = FixtureSocrata()

    def test_fetch_with_zip_bounds_the_soql_where(self):
        gateway.fetch("311", {"zip": "11217"}, transport=self.socrata)

        self.assertIn("incident_zip = '11217'", self.socrata.requests[0]["params"]["$where"])

    def test_fetch_combines_zip_and_since_clauses(self):
        gateway.fetch("311", {"zip": "11217", "since": "2026-05-01"}, transport=self.socrata)

        where = self.socrata.requests[0]["params"]["$where"]
        self.assertIn("created_date >= '2026-05-01T00:00:00'", where)
        self.assertIn("incident_zip = '11217'", where)

    def test_fetch_supports_until_and_borough_filters(self):
        gateway.fetch("311", {"since": "2026-01-01", "until": "2026-07-01", "borough": "BROOKLYN"}, transport=self.socrata)

        where = self.socrata.requests[0]["params"]["$where"]
        self.assertIn("created_date >= '2026-01-01T00:00:00'", where)
        self.assertIn("created_date < '2026-07-01T00:00:00'", where)
        self.assertIn("borough = 'BROOKLYN'", where)

    def test_fetch_with_until_filters_rows_client_side_too(self):
        records = gateway.fetch("311", {"until": "2026-05-01"}, transport=self.socrata)

        self.assertTrue(all(r["created_date"] < "2026-05-01" for r in records))


class GatewayAggregateTests(unittest.TestCase):
    def setUp(self):
        self.socrata = FixtureSocrata()

    def test_fetch_aggregate_311_returns_label_counts_for_window(self):
        counts = gateway.fetch_aggregate(
            "311",
            {"since": "2026-01-01", "until": "2026-07-01", "borough": "BROOKLYN"},
            transport=self.socrata,
        )

        self.assertEqual(counts, {"HEAT/HOT WATER": 2, "RODENT": 1})

    def test_fetch_aggregate_respects_window_bounds(self):
        counts = gateway.fetch_aggregate(
            "311",
            {"since": "2026-05-01", "until": "2026-07-01", "borough": "BROOKLYN"},
            transport=self.socrata,
        )

        self.assertEqual(counts, {"HEAT/HOT WATER": 1})

    def test_fetch_aggregate_pushes_group_and_window_to_soql(self):
        gateway.fetch_aggregate("311", {"since": "2026-01-01", "until": "2026-07-01", "borough": "BROOKLYN"}, transport=self.socrata)

        params = self.socrata.requests[0]["params"]
        self.assertIn("count(*)", params["$select"])
        self.assertIn("complaint_type", params["$group"])
        self.assertIn("borough = 'BROOKLYN'", params["$where"])

    def test_fetch_aggregate_hpd_maps_class_to_normalized_label(self):
        counts = gateway.fetch_aggregate("HPD", {"since": "2026-01-01", "borough": "BROOKLYN"}, transport=self.socrata)

        self.assertEqual(counts, {"CLASS C VIOLATION": 1, "CLASS B VIOLATION": 1})

    def test_fetch_aggregate_dob_groups_by_permit_type(self):
        counts = gateway.fetch_aggregate("DOB", {"since": "2026-01-01", "borough": "BROOKLYN"}, transport=self.socrata)

        self.assertEqual(counts, {"DM": 1, "ALT": 1})

    def test_fetch_aggregate_rows_returns_grouped_zip_label_matrix(self):
        rows = gateway.fetch_aggregate_rows(
            "311",
            {"since": "2026-01-01", "borough": "BROOKLYN"},
            group_by=("incident_zip", "complaint_type"),
            transport=self.socrata,
        )

        self.assertEqual(len(rows), 2)
        self.assertEqual({(r["incident_zip"], r["complaint_type"], r["count"]) for r in rows}, {("11217", "HEAT/HOT WATER", 2), ("11217", "RODENT", 1)})


class SocrataTransportTests(unittest.TestCase):
    def test_transport_parses_success_body(self):
        def fake_run(command, capture_output=True, text=True, timeout=70):
            return mock.Mock(
                returncode=0,
                stdout="HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n[{\"a\": 1}]\n200",
                stderr="",
            )

        with mock.patch("blockbrief.gateway.subprocess.run", side_effect=fake_run):
            rows = gateway.SocrataTransport().get_json("https://example.test/x.json", {"$limit": 1})

        self.assertEqual(rows, [{"a": 1}])

    def test_transport_surfaces_429_with_retry_after(self):
        def fake_run(command, capture_output=True, text=True, timeout=70):
            return mock.Mock(
                returncode=0,
                stdout='HTTP/1.1 429 Too Many Requests\r\nRetry-After: 3\r\nContent-Type: application/json\r\n\r\n{"message": "rate limit"}\n429',
                stderr="",
            )

        with mock.patch("blockbrief.gateway.subprocess.run", side_effect=fake_run):
            with self.assertRaises(SocrataHTTPError) as ctx:
                gateway.SocrataTransport().get_json("https://example.test/x.json", {})

        self.assertEqual(ctx.exception.status, 429)
        self.assertEqual(ctx.exception.retry_after, 3)
