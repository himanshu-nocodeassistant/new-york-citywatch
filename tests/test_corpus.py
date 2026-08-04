"""SQLite FTS5 corpus indexer seam (Day 6): build_corpus + search.

The corpus indexer is the deferred Day 6 retrieval upgrade: records are
normalized into an FTS5-backed SQLite database (full-text over label and
description, structured columns for filters), and ``search`` returns the
same canonical record dicts the retriever returns — so downstream modules
never know which backend produced the evidence.
"""

from __future__ import annotations

import pathlib
import tempfile
import unittest
from unittest import mock

from blockbrief import corpus
from blockbrief.brief import PlaceKey
from tests.support import load_records


class CorpusSearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = str(pathlib.Path(self.tmp.name) / "corpus.db")
        self.records = load_records("fixtures/rich_block.jsonl")
        corpus.build_corpus(self.db, self.records)

    def test_search_returns_canonical_record_dicts_for_matching_text(self):
        rows = corpus.search(self.db, topic="rat")

        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["label"] == "RODENT" for r in rows))
        self.assertEqual(
            set(rows[0]),
            {
                "dataset",
                "row_id",
                "url",
                "zip_code",
                "community_district",
                "record_type",
                "label",
                "description",
                "created_date",
            },
        )

    def test_every_topic_token_must_match(self):
        self.assertEqual(len(corpus.search(self.db, topic="heat water")), 6)
        self.assertEqual(corpus.search(self.db, topic="heat rodent"), [])

    def test_structured_filters_apply(self):
        rows = corpus.search(self.db, dataset="311", record_type="complaint")

        self.assertEqual(len(rows), 8)
        self.assertTrue(all(r["dataset"] == "311" for r in rows))

    def test_search_supports_window_bounds(self):
        rows = corpus.search(self.db, since="2026-05-01", until="2026-06-01")

        self.assertEqual(len(rows), 3)
        self.assertTrue(all("2026-05-01" <= r["created_date"] < "2026-06-01" for r in rows))

    def test_place_key_scoping_filters_zip_and_cd(self):
        rows = corpus.search(self.db, place_key=PlaceKey(zip_code="11217", community_district="BK06"))

        self.assertEqual(len(rows), 13)
        self.assertTrue(all(r["zip_code"] == "11217" and r["community_district"] == "BK06" for r in rows))

    def test_search_returns_top_k_by_relevance(self):
        rows = corpus.search(self.db, topic="violation", k=1)

        self.assertEqual(len(rows), 1)

    def test_empty_topic_returns_everything_ordered_by_recency(self):
        rows = corpus.search(self.db, k=100)

        self.assertEqual(len(rows), 13)
        self.assertEqual(rows[0]["row_id"], "DOB-2")  # newest created_date first

    def test_rebuild_is_idempotent(self):
        corpus.build_corpus(self.db, self.records)

        self.assertEqual(corpus.count(self.db), 13)


class CorpusBuildTests(unittest.TestCase):
    def test_missing_fts5_raises_clear_error(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = str(pathlib.Path(tmp.name) / "corpus.db")

        with mock.patch("blockbrief.corpus._fts5_available", return_value=False):
            with self.assertRaises(RuntimeError):
                corpus.build_corpus(db, [])
