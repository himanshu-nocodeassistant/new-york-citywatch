# How to manually vet a brief's citations

Every finding in a brief cites specific Socrata rows (311 complaints, DOB
permits, HPD violations). Here is the 5-step check a reviewer performs, with a
worked example (rich-park-slope's HPD row `19008063`).

## 1. The link proves the row exists — nothing more

Clicking a link like
`https://data.cityofnewyork.us/d/wvxf-dwi5/19008063` shows that Socrata has a
violation with that id. That is the only thing the link proves by itself.

## 2. Map the row to the block via its fields (the neighborhood name is never in the row)

The row does **not** contain the words "Park Slope" or "rich-park-slope".
Neighborhoods are derived from the row's location fields. Row `19008063` has:

| Field | Value | Meaning |
|---|---|---|
| `boro` | `BROOKLYN` | borough |
| `zip` | `11217` | ZIP code |
| `communityboard` | `6` | Brooklyn CD 6 |

ZIP 11217 + CD 6 **is** Park Slope — the block the brief covers. So this row
belongs to the block even though the name never appears.

## 3. The row must match the finding's subject

The finding was "CLASS A VIOLATION accounted for 436 records in the past 12
months." The row's `class` is `A`, and the `novdescription` is a housing-code
violation (missing superintendent sign). So the row is a member of the set the
claim describes.

## 4. The date must be inside the brief's window

`approveddate` is `2026-06-16`; the brief's 12-month window is
`2025-07-01`–`2026-07-01`. In window. ✓

## 5. Verify counts independently — one row never proves a count

A single row cannot prove "436 records". Counts come from the snapshot stats,
so reproduce them with the API. For this claim:

```text
https://data.cityofnewyork.us/resource/wvxf-dwi5.json?$select=count(*)
  &$where=zip='11217' AND communityboard='6' AND class='A'
  AND approveddate >= '2025-07-01T00:00:00'
  AND approveddate < '2026-07-01T00:00:00'
```

Expected: 646. The brief originally said 436 — the snapshot pull was dropping
rows (offset pagination without `$order`; see below), so the briefs' counts
were understated. The gateway now requests stable ordering
(`$order=approveddate, violationid`), which was verified to return exactly
`count(*)` (3,422 rows for zip 11217). The snapshots must be re-ingested and
the briefs re-rendered for the corrected counts.

## The general checklist

For every finding, confirm:

1. Link opens (HTTP 200, no 404).
2. Row's `zip`/community board match the brief's place key.
3. Row's class/label/description match the claim's subject.
4. Row's date is inside the brief's window.
5. Any number in the claim matches a count you can reproduce via
   `$select=count(*)` with the same filters.

`scripts/audit.py --verify-links` automates steps 1–4 (link, row existence,
zip/CD scope, snippet match, date) against the eval results; step 5 (count
reproduction) and the final "does the snippet truly support the claim" call
are the human's job.
