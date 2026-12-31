# Sourced failure data in the templates

Session `session_01G7qCujivZVhezLxTxntsGc`, builder. Written 31 Dec 2026, 09:20Z.

## Tasks and branches

| Task | PR | Branch | Head |
|---|---|---|---|
| Sourced failure data, good and bad case (E4-48) | #3636, open; takes the place of #3295 (closed) | `claude/assumed-range-values-2` | 75d02ed1773715daa277ac65c3a63da084cbf47b |
| Random stream per machine | #3279, on hold | `claude/one-random-stream-per-machine` | 2b023feed41c91d114d3f68c537bc67de0fa956d |
| the same, one more commit | none | `claude/one-random-stream-per-machine-wip` | f7d722fd0c65dc40e000d0e4588690870113baf1 |
| Grid connection ("PR 2"), waits for #3092 | none | `claude/grid-connection-outage-data-wip` | e81cd39bb47f51cd3d7a5eaac82de9d2ecd11b73 |
| Measuring scripts, plan for E4-09 | none | `claude/failure-data-scripts` | in `.scratch/template-outage-data/` |

#3317, #3390, #3437 and #3391 are with other sessions.

## #3636: state

- The code is that of #3295 at 61aa7d59 plus batch 87 (16d6562b) and two commits that change tests only. #3560 is not in it.
- OK on 75d02ed1: UX, GK A2. Security and second pass were OK on #3295 @290baf48 and are asked to renew.
- `tests/test_family_manifest.py` is red because of #3607, which came with batch 87. The merge lead names #3607's new head; it is merged here once, then the OKs are renewed. Until then nothing is pushed.
- After that: green CI, `scripts/coord/premerge.sh 3636`, "ready for batch <full sha>" to the merge lead.
- All figures, sources, times and hand-joined places are in the PR text.

## Next: the transformer follow-up (after #3636 and #3473 are on master; not started)

Owner decisions OUTAGE-DATA-5 and -6, with GK A2's terms:

- A transformer without a spare, good case: 1 failure in 30 years, 120 h to repair, about 4 h a year. Source: Kloeppel, in EUT report 93-E-276. Page and pair still have to be read there.
- Bad case stays: 0.0283 failures a year, 3,311 h, about 94 h a year. "Reached" must hold there.
- The present 18.1 h (1 in 65 years, 1,178.5 h) stays visible as pessimistic, with its source, and decides nothing.
- With a spare: 1 in 65 years, 192 h, 2.95 h a year. For longer entered hours take the smaller of the two ends. Test 192, 300 and 2,000 h at both ends.
- One place: `assumed_ranges.TRANSFORMER`, followed by `site_transformer_range`, `bop.power_transformer_above_10mva` and the ledger texts. The grid connection adds its breaker.
- Entered values and stored projects stay. Results on the old good case read "out of date".
- Before and after of every template to the coordinator first. Both data centres stay "missed", by hand calculation.

In the same PR, small texts:

- UX: in `site_shortfall._undecided_text` "whatever the search builds", and offer "or allow more hours in the goal".
- **First item (GK A2):** the study chain's sentence "there is no firm floor to hand to planning" (`study_record`, `ram_stage`). Say that the bad case is meant, name both hours of the feeder (5.83 and 1.95 against 3), advise the feeder's own data first and a less strict goal second. Where the good case misses the goal too, today's sentence stays.
- `eh_review.py` and `eh_study.py` still have two old wordings ("MC certification failed").

## Later

- E4-09, batteries that fail: the plan is on `claude/failure-data-scripts`, not yet built.
- A small UX PR: display names in the verdict sentence, neutral bar in `ReliabilityBullet`, "Simulating outages, case 3 of up to 24".
- No source found yet: the ammonia tank, and the two critical feeders of an entered site (issue 04 in `.scratch/template-outage-data/issues/`).

## Tests, all with highspy 1.16.1 (CI's version)

From `pypsa-gui/backend`, `PYTHONPATH=.:../..`. On 61aa7d59: parity, investment-case tripwires, all QA drivers, all harness pilots (`tests/qa_harness_pilot.py`), about 440 test files. 14,854 frontend tests on 10128f1a, the commit before it, which has the same frontend. On 75d02ed1: parity, tripwires, `test_template_names_in_engines.py`, type check, guards and the corrected cases.

## Files only I should change now

`services/adequacy/range_certificate.py`, `range_text.py`, `assumed_ranges.py`, `site_shortfall.py`, and the failure data in `project_templates/`.
