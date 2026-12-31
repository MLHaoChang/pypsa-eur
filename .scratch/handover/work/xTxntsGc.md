# Sourced failure data in the templates

Session `session_01G7qCujivZVhezLxTxntsGc`, builder. Closed 31 Dec 2026, about 11:45Z (owner's wrap-up). Everything below goes to session_01G7qCuivkC63sLKhvoffYqe.

## Tasks and branches

| Task | PR | Branch | Head |
|---|---|---|---|
| Sourced failure data, good and bad case (E4-48) | #3656, open; takes the place of #3636 and #3295 (both closed) | `claude/assumed-range-values-3` | cf86fb6834e2d199638ce9b7068c6a401b8d754c |
| Random stream per machine | #3279, on hold | `claude/one-random-stream-per-machine` | 2b023feed41c91d114d3f68c537bc67de0fa956d |
| the same, one more commit | none | `claude/one-random-stream-per-machine-wip` | f7d722fd0c65dc40e000d0e4588690870113baf1 |
| Grid connection ("PR 2"), waits for #3092 | none | `claude/grid-connection-outage-data-wip` | e81cd39bb47f51cd3d7a5eaac82de9d2ecd11b73 |
| Measuring scripts, plan for E4-09 | none | `claude/failure-data-scripts` | in `.scratch/template-outage-data/` |

#3317, #3390, #3437 and #3391 are with other sessions.

## #3656: state

- **Goes to session_01G7qCuivkC63sLKhvoffYqe.** Its base is #3598 @a657a9cf; no batch in it that isn't on master.
- **What lands is 82082a04, through #3600**, which is built on it. All four OKs and the owner's yes are on that head (says the coordinator). #3656 is closed once #3600 is on master. Push nothing more to it.
- One commit came after it, cf86fb68 (three browser test scripts). It does not land from here. session_01G7qCumW1EjKMH9VUN6b8zK takes what its own repair of the nightly journeys lacks into its own PR.
- CI's backend tests have never finished on this content (cancelled twice). The batch's full run is the first complete one. The harness pilots need up to 40 minutes there, your own site's journey up to 25.

### Gate files (at 82082a04; the rows marked * are cf86fb68 only)

| File in `pypsa-gui/` | What changes | Stricter or looser |
|---|---|---|
| `frontend/scripts/template-journeys.mjs` | exact verdict sentence for six templates; * the limit at its new place, gap 06 as two real steps | stricter |
| the same | time limit for your own site 25 min (857 s measured), staged microgrid 15 min (the general limit) | longer |
| `frontend/scripts/template-journeys-lib.mjs` | * the steps for the limit; the report says why a gap is open | no check looser |
| `frontend/scripts/template-journeys-verdict.mjs`, `.d.mts` | the sentences themselves (new) | stricter |
| `frontend/scripts/smoke-guided.mjs` | * the limit's new place, not in CI, not run | same |
| `backend/smoke/accept_harness_pilot.py` | a comment | same |
| `backend/tests/shard_times.json` | one line for the new test file | same |

### Table for the owner: hours short a year, worst stage

| Template | Goal | Before | Good case | Bad case | Verdict |
|---|---|---|---|---|---|
| Microgrid | 3 | 2.25 | 1.9 | 14.9 | not decided, as before; depends on the hospital feeder |
| Microgrid, staged | 3 | 2.0 | 1.9 | 9.1 | not decided, as before; depends on the hospital feeder |
| Data centre | 3 | 18.1 | 18.1 | 107 | missed, as before |
| Data centre, staged | 3 | 18.3 | 18.1 | 111 | missed, as before |
| Hydrogen hub | none | 2.2 | 2.4 | 14.7 | no goal |
| Hydrogen hub, staged | none | 3.3 | 4.2 | 23 | no goal |
| Ammonia, staged | none | 0.5 | 0.5 | 4.7 | no goal |
| Concentrator, staged | 3 | 9.4 | 8.6 | 56 | missed, as before |

Two effects to know: no template finds a plan for 3 h a year in a sizing search, as the search sizes for the bad case; and the microgrid's study chain stops at its reliability step.

## #3304 (small sites, E8-36 and E4-44): next step

- Branch `claude/elcc-small-assets`, head 9a4504ce3d0fa89e6f15dddf21187325fe7fdda6. GK, UX and second pass are OK there.
- Open: Security's ask of 29 December. `copt._exact_states` is built once per unit, so 440 units of two odd sizes take 185 s in `GET /results/copt`. Compute the table once per different pair of size and outage rate, or use the step with its `rough_table` sentence above a limit on units x states. Test with 440 units that checks the limit, not the time.
- Then merge master (`mc.py`, `copt.py`) after #3656. Its engine revision is 12, that of #3656 is 13. All OKs again.

- All figures, sources, times and hand-joined places are in the PR text.

## Next: the transformer follow-up (after #3656 and #3473 are on master; not started)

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

## Found on the way, not fixed

- The guided tour's step 8 points at `hub-goal-lole` (`backend/data/guides/eh_fmea_guide.json`), which no longer exists where the integrated design's goal shows. It should probably be `hub-goal-lole-shared`; `test_guides.py` and `HubDesignPanel.flow.test.tsx` pin the old one.
- The journeys of the hydrogen hubs, ammonia and the hybrid plant accept any figure in hours a year (on master already).
- In `template-journeys.mjs` the 480 s of the concentrator, once an extension, is now the tightest limit (206 s measured here, 301 s in CI).

## Later

- E4-09, batteries that fail: the plan is on `claude/failure-data-scripts`, not yet built.
- `claude/failure-data-scripts` holds the closed batch 87 (16d6562b): for a PR, put its one commit on master first.
- A small UX PR: display names in the verdict sentence, neutral bar in `ReliabilityBullet`, "Simulating outages, case 3 of up to 24".
- No source found yet: the ammonia tank, and the two critical feeders of an entered site (issue 04 in `.scratch/template-outage-data/issues/`).

## Tests, all with highspy 1.16.1 (CI's version)

From `pypsa-gui/backend`, `PYTHONPATH=.:../..`. On 61aa7d59: parity, investment-case tripwires, all QA drivers, all harness pilots (`tests/qa_harness_pilot.py`), about 440 test files. 14,854 frontend tests on 10128f1a, the commit before it, which has the same frontend. On 82082a04: parity, tripwires, `test_family_manifest.py`, `test_template_names_in_engines.py`, type check, guards and the corrected cases.
