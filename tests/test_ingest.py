"""Snapshot writer: idempotent upsert + atomic manifest writes.

These are pure file primitives behind the Day 6 eval-block ingestion script:
records merge by (dataset, row_id) so re-pulling a cutoff day is idempotent,
and writes go through a temp file + atomic rename so a failed run never
leaves a half-written snapshot.
"""

import json
import pathlib
import tempfile
import unittest

from blockbrief import ingest


class SnapshotWriterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)

    def test_upsert_adds_new_rows_and_keeps_existing(self):
        path = self.root / "snapshot.jsonl"
        ingest.upsert_records(str(path), [{"dataset": "311", "row_id": "A", "label": "x"}])
        ingest.upsert_records(str(path), [{"dataset": "HPD", "row_id": "B", "label": "y"}])

        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        self.assertEqual({(r["dataset"], r["row_id"]) for r in rows}, {("311", "A"), ("HPD", "B")})

    def test_upsert_replaces_row_with_same_key(self):
        path = self.root / "snapshot.jsonl"
        ingest.upsert_records(str(path), [{"dataset": "311", "row_id": "A", "label": "old"}])
        ingest.upsert_records(str(path), [{"dataset": "311", "row_id": "A", "label": "new"}])

        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["label"], "new")

    def test_write_is_atomic_and_leaves_no_temp_files(self):
        path = self.root / "snapshot.jsonl"
        ingest.upsert_records(str(path), [{"dataset": "311", "row_id": "A", "label": "x"}])

        self.assertTrue(path.exists())
        self.assertEqual(list(self.root.glob("snapshot.jsonl.*.tmp")), [])

    def test_manifest_written_atomically(self):
        path = self.root / "manifest.json"
        ingest.write_manifest(str(path), {"snapshot_date": "2026-08-04", "version": "v1"})

        self.assertEqual(json.loads(path.read_text())["version"], "v1")
        self.assertEqual(list(self.root.glob("manifest.json.*.tmp")), [])


class BaselineWriterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.records = [
            {"dataset": "311", "row_id": "a", "community_district": "BK06", "label": "HEAT/HOT WATER", "created_date": "2026-05-01"},
            {"dataset": "311", "row_id": "b", "community_district": "BK06", "label": "HEAT/HOT WATER", "created_date": "2026-06-02"},
            {"dataset": "HPD", "row_id": "c", "community_district": "BK06", "label": "HEAT VIOLATION", "created_date": "2026-04-10"},
            {"dataset": "311", "row_id": "d", "community_district": "MN04", "label": "NOISE", "created_date": "2026-06-20"},
            {"dataset": "311", "row_id": "e", "community_district": "BK06", "label": "NOISE", "created_date": ""},  # undated: totals only
            {"dataset": "311", "row_id": "f", "community_district": "BK06", "label": "RODENT", "created_date": "2026-07-10"},  # partial snapshot month
        ]

    def test_baselines_group_by_borough_and_stamp_coverage_dates(self):
        baselines = ingest.compute_baselines(self.records, window_months=12, snapshot_date="2026-07-15", housing_units={"BK": 1000})

        self.assertEqual(baselines["window_months"], 12)
        self.assertEqual(baselines["coverage_start"], "2025-07-01")
        self.assertEqual(baselines["coverage_end"], "2026-07-01")
        self.assertEqual(baselines["BK"]["housing_units"], 1000)
        self.assertEqual(baselines["BK"]["datasets"]["311"]["total"], 2)  # undated + partial month excluded
        self.assertEqual(baselines["BK"]["datasets"]["311"]["by_label"], {"HEAT/HOT WATER": 2})
        self.assertIn("MN", baselines)

    def test_build_manifest_carries_bbox_and_coverage_stamps(self):
        baselines = ingest.compute_baselines(self.records, window_months=12, snapshot_date="2026-07-15")

        manifest = ingest.build_manifest(
            snapshot_date="2026-07-15",
            version="live-1",
            model_version="gpt-4o-mini",
            source_files=["snapshot.jsonl"],
            place={"housing_units": 1000},
            baselines=baselines,
            bbox=(40.6, -74.0, 40.7, -73.9),
        )

        self.assertEqual(manifest["place"]["bbox"], (40.6, -74.0, 40.7, -73.9))
        self.assertEqual(manifest["baselines"]["coverage_end"], "2026-07-01")
        self.assertEqual(manifest["version"], "live-1")

    def test_build_manifest_carries_zip_benchmarks_when_present(self):
        manifest = ingest.build_manifest(
            snapshot_date="2026-07-01",
            version="live-1",
            model_version="deepseek-chat",
            source_files=["snapshot.jsonl"],
            place={"housing_units": 1000, "zip_benchmarks": {"zip_code": "11217", "labels": {}}},
            baselines={"window_months": 12},
            bbox=(1, 2, 3, 4),
        )

        self.assertEqual(manifest["place"]["zip_benchmarks"]["zip_code"], "11217")

    def test_read_records_round_trips_written_snapshot(self):
        path = self.root / "snapshot.jsonl"
        ingest.upsert_records(str(path), self.records)

        rows = ingest.read_records(str(path))

        self.assertEqual(len(rows), len(self.records))
        self.assertEqual({(r["dataset"], r["row_id"]) for r in rows}, {("311", "a"), ("311", "b"), ("HPD", "c"), ("311", "d"), ("311", "e"), ("311", "f")})


class ZipBenchmarkTests(unittest.TestCase):
    def setUp(self):
        # matrices[dataset][zip] -> {label: count}
        self.matrices = {
            "311": {
                "11226": {"HEAT/HOT WATER": 11452, "NOISE": 3000},
                "11217": {"HEAT/HOT WATER": 1392},
                "11201": {"HEAT/HOT WATER": 500},
            },
            "HPD": {
                "11226": {"CLASS B VIOLATION": 20000},
                "11217": {"CLASS B VIOLATION": 2000},
            },
        }

    def test_zip_benchmarks_compute_rank_share_and_percentile(self):
        label_counts = {"HEAT/HOT WATER": 11452, "CLASS B VIOLATION": 20000}

        benchmarks = ingest.zip_benchmarks(label_counts, self.matrices, borough="BK", zip_code="11226")

        heat = benchmarks["labels"]["HEAT/HOT WATER"]
        self.assertEqual(heat["zip_count"], 11452)
        self.assertEqual(heat["zip_rank"], 1)  # highest of the 3 ZIPs
        self.assertEqual(heat["zip_total"], 3)
        self.assertEqual(round(heat["percentile"], 3), 0.333)
        self.assertEqual(heat["borough_total"], 13344)
        self.assertEqual(round(heat["borough_share"], 4), round(11452 / 13344, 4))

    def test_zip_benchmarks_rank_2_for_middle_zip(self):
        label_counts = {"HEAT/HOT WATER": 1392}

        benchmarks = ingest.zip_benchmarks(label_counts, self.matrices, borough="BK", zip_code="11217")

        heat = benchmarks["labels"]["HEAT/HOT WATER"]
        self.assertEqual(heat["zip_rank"], 2)
        self.assertEqual(heat["zip_count"], 1392)

    def test_zip_benchmarks_handles_label_without_matrix_data(self):
        benchmarks = ingest.zip_benchmarks({"MYSTERY": 5}, self.matrices, borough="BK", zip_code="11226")

        self.assertEqual(benchmarks["labels"]["MYSTERY"]["zip_rank"], None)
        self.assertIsNone(benchmarks["labels"]["MYSTERY"]["borough_share"])
