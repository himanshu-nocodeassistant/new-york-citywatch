"""Evidence Retriever seam: retrieve(records, k, topic, ...) -> top-K rows.

Confirmed as a Day 4 seam alongside gateway/resolver: the retriever is a
pure public interface whose job is deterministic filtering and ranking
(structured filters, topic match, recency), so it earns direct tests. The
records argument is already place-key-scoped by the Location Resolver
(the PRD's ``retrieve(place_key, topic, k)`` is realized as records +
filters inside the pipeline).
"""

import unittest

from blockbrief.retriever import retrieve, retrieve_for_stats

RECORDS = [
    {"dataset": "311", "record_type": "complaint", "label": "HEAT/HOT WATER", "description": "Heat and hot water not working in apartment building", "created_date": "2026-06-01", "row_id": "r1", "url": "u1"},
    {"dataset": "311", "record_type": "complaint", "label": "RODENT", "description": "Rat sightings in the rear yard", "created_date": "2026-05-20", "row_id": "r2", "url": "u2"},
    {"dataset": "HPD", "record_type": "violation", "label": "HEAT/HOT WATER VIOLATION", "description": "Heat and hot water violation issued", "created_date": "2026-05-02", "row_id": "r3", "url": "u3"},
    {"dataset": "DOB", "record_type": "permit", "label": "ALTERATION PERMIT", "description": "Alteration permit for boiler replacement", "created_date": "2026-04-20", "row_id": "r4", "url": "u4"},
    {"dataset": "311", "record_type": "complaint", "label": "HEAT/HOT WATER", "description": "No heat in building", "created_date": "2026-03-02", "row_id": "r5", "url": "u5"},
    {"dataset": "311", "record_type": "complaint", "label": "NOISE", "description": "Loud construction noise", "created_date": "", "row_id": "r6", "url": "u6"},
]


def _ids(rows):
    return [r["row_id"] for r in rows]


class RetrieveTests(unittest.TestCase):
    def test_returns_top_k_by_recency(self):
        self.assertEqual(_ids(retrieve(RECORDS, k=2)), ["r1", "r2"])

    def test_topic_filters_on_label_or_description_case_insensitively(self):
        self.assertEqual(_ids(retrieve(RECORDS, topic="heat")), ["r1", "r3", "r5"])

    def test_multiple_topic_tokens_must_all_match(self):
        # "water" matches r1/r3/r5 labels; only r1 also contains "not".
        self.assertEqual(_ids(retrieve(RECORDS, topic="water not")), ["r1"])

    def test_no_match_returns_empty(self):
        self.assertEqual(retrieve(RECORDS, topic="zombie"), [])

    def test_dataset_filter_restricts_to_one_dataset(self):
        self.assertEqual(_ids(retrieve(RECORDS, dataset="HPD")), ["r3"])

    def test_record_type_filter_restricts_to_one_record_type(self):
        self.assertEqual(_ids(retrieve(RECORDS, record_type="permit")), ["r4"])

    def test_since_filter_excludes_older_rows_and_missing_dates(self):
        self.assertEqual(_ids(retrieve(RECORDS, since="2026-05-01")), ["r1", "r2", "r3"])

    def test_rows_with_missing_dates_rank_last(self):
        self.assertEqual(_ids(retrieve(RECORDS, k=6))[-1], "r6")

    def test_label_filter_selects_only_that_label(self):
        self.assertEqual(_ids(retrieve(RECORDS, label="RODENT")), ["r2"])


class StatsAwareRetrievalTests(unittest.TestCase):
    def setUp(self):
        self.stats = {
            "windows": {
                "12m": {
                    "by_label": {
                        "HEAT/HOT WATER": 2,
                        "RODENT": 1,
                        "HEAT/HOT WATER VIOLATION": 1,
                        "ALTERATION PERMIT": 1,
                    }
                }
            }
        }

    def test_retrieve_for_stats_covers_top_labels_and_datasets(self):
        rows = retrieve_for_stats(RECORDS, self.stats, k=6)

        self.assertEqual(len(rows), 5)  # r6 (missing date) is not in the top labels
        self.assertEqual(
            {r["label"] for r in rows},
            {"HEAT/HOT WATER", "RODENT", "HEAT/HOT WATER VIOLATION", "ALTERATION PERMIT"},
        )
        self.assertEqual({r["dataset"] for r in rows}, {"311", "HPD", "DOB"})

    def test_retrieve_for_stats_caps_at_k_without_duplicates(self):
        rows = retrieve_for_stats(RECORDS, self.stats, k=3)

        self.assertLessEqual(len(rows), 3)
        self.assertEqual(len({(r["dataset"], r["row_id"]) for r in rows}), len(rows))
