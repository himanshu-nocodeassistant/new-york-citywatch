"""Location Resolver seam: place_key(zip, community_district) -> PlaceKey.

Confirmed as a Day 3 seam alongside the Data Gateway: the resolver is a pure
public interface whose entire job is edge-case behavior (spanning ZIPs,
malformed input, borough ranges), so it earns direct tests rather than being
smuggled through brief fixtures. ``records_for`` is public resolver behavior
(the canonical membership rule), not a private helper.

Reference geography is pinned in blockbrief/location_reference.json and was
verified against public NYC sources: 11217 -> Brooklyn CD6 (Park Slope),
10001 -> Manhattan CD4 (Chelsea), 10025 -> Manhattan CD7 + CD9 (Upper West
Side / Morningside Heights), and CD ranges BX 01-12, BK 01-18, MN 01-12,
QN 01-14, SI 01-03.
"""

import unittest

from blockbrief.brief import PlaceKey
from blockbrief.location import place_key, records_for

SPANNING_RECORDS = [
    {"zip_code": "10025", "community_district": "MN07", "label": "upper-west"},
    {"zip_code": "10025", "community_district": "MN09", "label": "morningside"},
    {"zip_code": "11217", "community_district": "BK06", "label": "park-slope"},
]


class PlaceKeyValidationTests(unittest.TestCase):
    def test_normalizes_zip_and_community_district(self):
        self.assertEqual(place_key(" 11217 ", "bk06"), PlaceKey(zip_code="11217", community_district="BK06"))

    def test_zip_must_be_five_digits(self):
        for bad in ("", "1121", "1121a", "112174"):
            with self.subTest(zip_code=bad):
                with self.assertRaises(ValueError):
                    place_key(bad, "BK06")

    def test_zip_must_be_a_new_york_city_zip(self):
        with self.assertRaises(ValueError):
            place_key("60601", "BK06")

    def test_community_district_must_be_borough_code_plus_two_digits(self):
        for bad in ("", "BK", "BK8", "K06", "6"):
            with self.subTest(cd=bad):
                with self.assertRaises(ValueError):
                    place_key("11217", bad)

    def test_district_must_be_within_borough_range(self):
        for cd in ("BK19", "MN13", "SI04", "BX13", "QN15"):
            with self.subTest(cd=cd):
                with self.assertRaises(ValueError):
                    place_key("10001", cd)

    def test_district_boundaries_are_accepted(self):
        self.assertEqual(place_key("10463", "BX12").community_district, "BX12")
        self.assertEqual(place_key("11249", "BK18").community_district, "BK18")
        self.assertEqual(place_key("11101", "QN14").community_district, "QN14")
        self.assertEqual(place_key("10301", "SI03").community_district, "SI03")

    def test_spanning_zip_accepts_each_known_district(self):
        mn07 = place_key("10025", "MN07")
        mn09 = place_key("10025", "MN09")
        self.assertEqual((mn07.zip_code, mn07.community_district), ("10025", "MN07"))
        self.assertEqual((mn09.zip_code, mn09.community_district), ("10025", "MN09"))
        self.assertNotEqual(mn07, mn09)

    def test_spanning_zip_rejects_unknown_district_instead_of_guessing(self):
        with self.assertRaises(ValueError):
            place_key("10025", "MN04")

    def test_known_zip_rejects_wrong_community_district(self):
        with self.assertRaises(ValueError):
            place_key("11217", "BK08")

    def test_unmapped_zip_accepts_format_valid_key(self):
        # Not yet in the reference table: format-valid keys pass through
        # (the resolver refuses to guess, not to accept).
        self.assertEqual(place_key("10463", "BX08").community_district, "BX08")


class RecordsForTests(unittest.TestCase):
    def test_keeps_only_rows_matching_zip_and_community_district(self):
        rows = records_for(PlaceKey(zip_code="10025", community_district="MN07"), SPANNING_RECORDS)
        self.assertEqual([r["label"] for r in rows], ["upper-west"])
