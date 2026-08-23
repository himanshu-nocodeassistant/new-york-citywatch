# City Watch: project journey and story notes

This is a source document for writing posts, essays, and short updates about
City Watch. It is not launch copy. The point is to keep the useful details in
one place, including the parts that are unfinished or uncomfortable.

The project turns NYC public records into a short, cited brief about a ZIP code
and community district. The brief can talk about complaints, permits, and
housing violations, but every claim is supposed to point back to a source row.
The project is small enough to inspect closely. That has been the advantage.

## The short version

I started with a question that sounded easier than it was: can a language model
turn messy public city data into a useful neighborhood brief without inventing
the story?

The first version could produce a report. Then the work became less about
writing and more about checking. We had to decide what counts as a place, close
the reporting window, keep evidence inside that place, verify numbers before
asking a model to judge them, and make quiet or ambiguous areas sound quiet or
ambiguous.

The system eventually passed a real-data eval. A few days later, manual vetting
found that one reported HPD count was 436 when the API returned 646. The model
was not the only thing that could be wrong. The data gateway had paginated a
changing endpoint without a stable order, then silently deduplicated rows that
overlapped between pages.

That changed the conclusion. A passing eval was evidence that the pipeline had
some useful guardrails. It was not evidence that the data was ready to trust.

## What we were trying to build

The working idea was a "block brief":

- Give the system a ZIP code and community district, not a vague neighborhood
  name.
- Pull records from NYC 311, DOB, and HPD datasets.
- Compute the counts and comparisons in code.
- Give the language model a small, relevant evidence set.
- Let it write the explanation, not the numbers.
- Verify each finding against the snapshot before it reaches the report.
- Show the source links and caveats instead of hiding uncertainty.

The project deliberately uses ZIP plus community district as its place key.
That matters because ZIP 10025 crosses community districts. A brief for MN07
should not quietly include rows from MN09 just because both records have the
same ZIP.

## The build, in rough order

### 1. Start with a narrow question

The project did not begin as a general city intelligence system. The first
scope was one question type, a small set of public datasets, and a report that
could be checked by hand.

That constraint helped. It made it possible to ask whether a single claim was
supported, rather than debate whether the whole product felt intelligent.

### 2. Make the place explicit

The location resolver validates ZIP and community district combinations and
keeps spanning ZIPs separate. It errors instead of guessing when it has a
known mismatch.

This was an early design decision with an unglamorous payoff: it prevents a
geographic mistake from becoming a polished paragraph.

### 3. Separate statistics from prose

The stats engine owns calendar windows, label counts, monthly trends, and
borough comparisons. The model receives those values as context, but it does
not calculate them.

The reporting window uses completed calendar months. A row from a partial
snapshot month can remain in the stored data, but it can't be used as recent
evidence for a completed 12-month claim. Rows without dates are not treated as
dated evidence.

### 4. Build the verifier before trusting the writer

The composer produces strict JSON. A finding has a claim, confidence level,
timeframe, and evidence references. The verifier checks whether those
references resolve and whether the confidence tier is defensible.

One rule became especially important: Strong requires evidence from at least
two distinct datasets. Two rows from one dataset can support a Moderate finding
at most.

### 5. Test the awkward cases

The eval set includes documented, quiet, and ambiguous blocks. It also includes
an empty block, missing dates, a partial month, a noisy complaint stream, and a
ZIP that spans community districts.

The quiet cases exposed a common failure mode. If the system is rewarded only
for saying something, it will say something. The correct answer for thin data
is sometimes a short brief with caveats and no confident findings.

### 6. Use real data and let it break the assumptions

The fixture tests were useful, but the real-data run exposed problems that
fixtures could not. Recent rows were dominated by parking complaints, so a
recency-only retriever often had no evidence for heat or housing violations.
The retrieval strategy became stats-aware and started contributing rows for
the labels that actually mattered in the snapshot.

Other real-data fixes included:

- deterministic number checks before the LLM judge;
- accepting a row label when a 311 descriptor is only "Other" or "N/A";
- limiting large borough contexts to the labels that matter;
- enforcing maximum findings for quiet blocks;
- correcting Socrata row permalink formats;
- retrying once when a data-rich block produces an empty composer response.

## The result that changed the story

On 2026-08-05, the real-data eval passed its regression gate across eight
blocks. The recorded run reported 100% citation validity, 100% post-verifier
claim support, full coverage for the documented blocks, full hedge behavior for
the thin blocks, and zero fabricated citations.

Those numbers were useful, but they measured the pipeline against the snapshots
it had ingested. They did not prove that the snapshots were complete.

On 2026-08-10, manual vetting reproduced one HPD count from the API. The brief
said 436 CLASS A violations. The independent count was 646. The missing 210
rows traced back to offset pagination without a stable `$order` clause.

The client had a deduplication guard. It did its job too literally. When page
boundaries shifted, the client saw repeated rows, discarded them, and stopped
before it had the complete result.

The fix was small: add a deterministic order for each dataset. The lesson was
larger. A clean citation can still support an incomplete aggregate. Row-level
validity and count-level truth are different checks.

## Decisions worth explaining

### Why use an LLM at all?

The model is useful for turning a structured snapshot into readable prose,
choosing which supported observations belong together, and stating caveats in
plain language. It is not the right place to decide what a count is or whether
a row belongs to a community district.

### Why keep the source rows?

Because a number without a path back to the source is hard to inspect. A reader
should be able to open the row, check its ZIP and community board, inspect the
date, and decide whether the finding overstates what the record says.

### Why keep quiet and ambiguous blocks?

Because a system that only works when the data tells a neat story is not much
use. The uncertain cases are where the product’s behavior matters most.

### Why not treat a passing eval as the finish line?

Because the eval can be internally consistent and still be built on an
incomplete snapshot. We re-ingested all eight blocks into fresh snapshots,
ran the full eval again, and had a reviewer check the sampled citations.

## Some questions remain

- All eight real snapshots are now refreshed after the pagination fix. The
  full eval passed with 100% citation validity and 100% post-verifier claim
  support. A reviewer approved the sampled citations in all eight blocks.
- Some golden-set notes describe ZIP-wide counts while the brief uses ZIP plus
  community district counts. Those scopes need to be labeled clearly.
- The Navy Yard note says there were no DOB records, while the current local
  snapshot contains DOB rows. The quiet classification needs to be checked
  against the refreshed data.
- The manual audit checks a sample. It doesn't replace independent review of
  every important aggregate.
- DOB's `dobrundate` is an ingestion or run date, not a clean permit issuance
  date. That makes DOB activity harder to interpret in a 12-month brief.
- Housing-unit denominators and full ZIP to community-district reference data
  remain later work.

The current result is good enough to treat the POC as reviewed. It isn't a
claim that every aggregate has been checked by hand, and the scope and DOB
notes above still need product decisions.

These are not footnotes to hide. They are part of the current state of the
project.

## The checks made the work better

The quality improved when each broad claim became a narrow question:

- Is this row in the place?
- Is its date inside the window?
- Does its subject match the claim?
- Can someone reproduce the count independently?
- Does the confidence level fit the evidence?
- What would make this brief misleading even if every citation opened?

The same approach improved the writing. A brief became more useful when it
stated what the data could show, what it could not show, and how much of the
available data was only a sample of the evidence shown to the model.

## Addendum: the 2026-08-17 refresh (control characters and the 311 hotline)

The two pilot blocks were re-pulled with the pagination fix in place. Rate
limiting did not block this time; the hardening from the last postmortem
(monthly chunks, deterministic ordering, trimmed `$select`) held up. The
refresh finished cleanly. It pulled 29,908 records for Park Slope (11217/BK06) and
94,509 for Flatbush (11226/BK14), including the corrected 646 CLASS A count.
Then the eval gate failed. Twice. Each failure was a new bug, and neither was
in the data counts.

First failure (Park Slope): the composer wrote the correct violation finding,
"CLASS A VIOLATION accounted for 646 records," but the verifier dropped it.
The citation text did not match the stored row byte-for-byte. NYC's HPD
dataset stores apostrophes as the control character 0x1A in `novdescription`:
the row literally said `BUILDING\x1aS ENTRANCE`. The model copied the snippet
verbatim and rendered the control character as a normal apostrophe; the
verifier's exact-match check rejected it. One byte, and a true finding
disappeared. 1,069 of 3,422 HPD rows in that snapshot carried the character.
The fix was small and at the right layer: normalize 0x1A to a real apostrophe
when ingesting, and clean the existing snapshots in place. Future pulls are
clean automatically.

Second failure (Flatbush): the heat finding, "HEAT/HOT WATER accounted for
7,221 records in the past 12 months, the most common 311 complaint type," was
dropped before the judge ever saw it. The deterministic number check parsed
"311" as a claimed count (7,221 and 311), found no 311 in the stats table, and
flagged the claim as a mismatch. The same check that once caught a wrong count
(8,449 vs 7,741) now threw away a right one because the NYC service line looks
like a number. The fix taught the verifier that "311" followed by
complaint/request/calls/etc. is a proper noun, not a count.

Outcome: both blocks now pass (GATE PASS), citation validity 100%, claim
support 100% pre and post, coverage ✓, zero fabrications, 160 offline tests
green. The failed eval reports are still in `results/`, kept on purpose: they
are the evidence for this addendum.

The honest limit: a passing eval is a snapshot of behavior, not proof of
generality. Both bugs surfaced only because the data was pulled again with a
new pipeline path. The sources were the same, but the failure modes were different.

## Notes for social posts and essays

The most appealing material is not a claim that the system is revolutionary.
It is the sequence of ordinary problems that changed the design.

Good post angles:

1. A model passed the eval. Then a human checked one number.
2. Why ZIP code alone was not a good enough definition of a neighborhood.
3. The difference between a valid citation and a complete count.
4. How a quiet block changed the product requirements.
5. Why exact numbers should be computed before asking an LLM to explain them.
6. The pagination bug: a dedupe guard can hide missing data.
7. What stats-aware retrieval means when the newest records are all parking.
8. What a useful failure report looks like when the answer is "we need to
   re-ingest before trusting this."
9. The dataset stored apostrophes as a hidden control character, and the
   citation checker caught the difference.
10. The number checker mistook "311" the hotline for the number 311: named
    entities that look like counts.
11. Why re-running on fresh data found two bugs the original eval never hit.

For each post, keep one scene, one technical detail, and one honest limit. The
scene gives the reader a reason to care. The detail makes it real. The limit
keeps the post from turning into a demo script.

Useful raw details include:

- 436 versus 646 HPD violations;
- the 210-row gap;
- ZIP 10025 crossing MN07 and MN09;
- a 16-record block that should not produce a confident trend;
- 155 offline tests passing while the real snapshots still needed review;
- the distinction between 311 complaints and housing-code violations;
- `BUILDING\x1aS ENTRANCE` versus `BUILDING'S ENTRANCE`. One byte dropped the whole
  finding dropped;
- 1,069 of 3,422 HPD rows in Park Slope carrying the control character;
- "the most common 311 complaint type" parsing as the count 311;
- 29,908 and 94,509 refreshed records, both blocks GATE PASS.

Avoid turning those details into a neat moral too quickly. It is enough to say
what happened, what changed in the code, and what remains open.

## Source trail

- [Project context](../CONTEXT.md)
- [Product requirements and eval rules](../PRD.md)
- [Postmortem and real-data findings](postmortem.md)
- [Manual verification runbook](vetting.md)
- [README and measured project status](../README.md)
- [Golden eval set](../eval/golden_set_real.json)
- [Latest ingestion safeguard commit](../scripts/ingest_eval_blocks.py)

## A note to future me

Keep the dates and numbers attached to their source. If a later ingestion
changes the count, update the story instead of smoothing over the difference.
The interesting part of this project is not that the first version was right.
It is that the checks made it possible to find where it was wrong.
