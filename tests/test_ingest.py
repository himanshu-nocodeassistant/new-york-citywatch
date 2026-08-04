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
