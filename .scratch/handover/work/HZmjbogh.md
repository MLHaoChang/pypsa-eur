# Builder, session_01G7qCum1zGFAQA3HZmjbogh

State at 2026-12-31 10:50Z. **This session ends here; everything below is free for a successor.** Role: builder of engine check E2 (load flow and fault levels) and its fixes. Issue 24 (#3120, #3158) is done.

## Tasks and PRs

| PR / task | Branch | Head | State |
|---|---|---|---|
| #3276 relay judged on the side where it measures (E2-24); contains all of #3243 | claude/relay-side-of-transformer | 428cd7cf15bfcdc5d739bcb04bf1f6a7c460d181 | conflicts with master; needs one hand merge at its turn |
| the same, with master 73d9cac8 joined by hand | claude/relay-side-of-transformer-wip | 3e802c4649ee04b5c0c0ee1e64e71e22de6ef78f | rehearsal, no PR, not reviewed |
| #3243 loss of every grid connection (E4-15) | claude/grid-loss-every-connection | f76a5f5a8e2b7a525223e37b5fb567b991c57171 | lands inside #3276 (coordinator, 30 December): #3276 contains every commit of it. Do not land or change it separately. Other lists here still show it as waiting for task 02: ask the coordinator which holds |
| #3306 outage screens keep reactive limits | claude/outage-screens-reactive-limits | 08db73d8da76139537e4eec12c7698e2b53dc796 | open, driven by session ...KrcsCAq3 |
| Engine check E2, report and findings | claude/engine-check-e2-loadflow | f65adcbdd0dc5cec33319917d09d5f557e812794 | no PR until the coordinator says so |
| E2-15b rating assumptions as settings | claude/rating-assumptions-inputs | 058ed926fc20c9c39b32d63b7393978c57f6ff47 | WIP, no PR; next step in `.scratch/engine-check-2026-12-22/e2-15b-next-step.md` there |

## Done

Merged: #3115, #3120, #3158, #3187, #3239, #3372, #3393, #3411, #3418. E2-21 is complete apart from #3306.

## Unpublished

Nothing. Every local checkout was looked through: what is left there is on master, on the branches above, or a trial merge.

## Next step for #3276

The merge lead names the master commit and the engine revision (20 at the last message, 31 December 08:59Z: after #3301 17, #3304 18, #3497 19; the number has moved several times, so ask before the push). Then, in this order:

1. Merge that master commit into claude/relay-side-of-transformer once, using the -wip branch as the pattern for the conflicts. Take over the corrected figure in the release note (78.3 MWh), which only -wip has.
2. Put the number in `_GRID_LOSS` in `services/adequacy/engine_revision.py` (12 there now). In `test_every_revision_has_its_rule` the set of revisions without a study of their own is `{3, 4, 6, 10, 11}`; correct it to what master then has. Keep every `made < n` line.
3. Regenerate the generated files, run the affected tests and `scripts/coord/prepush.sh`, push once.
4. PR text: contains #3243; what the revision does to saved studies (a saved off-grid stress or sizing is marked out of date unless the one link it cut is the whole grid connection); the new table below; `FAULT_RULE` is now `one-solve-end-of-fault-relay-side-3`; tests with their head.
5. Ask once, on that head: Security (its first look at #3276), GK GridSpine, GK A2 (for #3243), UX, second pass. The OKs on 428cd7cf do not cover the hand merge. All OK: send the head to the merge lead.

Choices in the hand merge that a reviewer should read:

- `island_sc.relay_check`, `island_sc_seq.earth_fault_relay_check`: a relay without a side is calculated once per side, each with its own cable temperature.
- `campus_electrical_service._older_checks`: all marks for a changed rule (harmonic sources, island rules, fault rule, low-voltage minimum) are together under `older_rule`, not under "inputs changed".
- Two faults that git joined without a conflict are corrected: the per-side columns of the branch table, and a call of `_running_rule_pins`, which master renamed.

## Measurements and local test results

On -wip: 364 backend and GridSpine files ran one at a time without a failure (a few hold only helpers and no tests), including all `tests/test_integrated_design*.py` and `test_campus_electrical_service.py` (217 tests). The relay tests and one page test were corrected to master's new voltage factor, cable heat and texts. Page tests: 22 files of the campus form, island section, run monitor and study results pass; types pass. Not run: about 165 loosely related files, the full page tests, `prepush.sh`.
HiGHS 1.16.1 came from a separate folder first on PYTHONPATH, because this environment installs 1.14.0.
`test_microgrid_gfm_demo.py` takes 25 minutes, the same on master 73d9cac8.

2 MVA 20/0.4 kV Dyn5, one 12.5 MVA generator set, fault at 0.4 kV, both settings need 1.5 kA (`repro/e2_relay_side_example.py` on the E2 branch):

| | Master 73d9cac8 | Side hv | Side lv |
|---|---|---|---|
| Phase current | 0.609 kA, blind | 0.609 kA, blind | 30.45 kA, sees it |
| Earth current | 33.71 kA, "sees it" | 0 kA, blind | 33.71 kA, sees it |
| Grid-to-island ratio | 78.2 | 1.56 | 1.56 |

## Findings and later work, not started

All on the E2 branch under `.scratch/engine-check-2026-12-22/`: E2-15a (low-voltage tolerance, `e2-15a-low-voltage-tolerance.md`, with the gatekeeper's eight conditions), E2-19, E2-20, E2-25, E2-26 (new, found by reading, not measured). Also open: 28 settings that hold lists, the Excel input workbook and hourly values were not tried in the "typed values survive" check; remedial walk with redispatch, lambda, three-winding transformers and series capacitors were not recomputed. All of it waited for the coordinator's go.

## Files

#3276 and #3243 change `gridspine/static/island_sc.py`, `island_sc_seq.py`, `island_hours.py`, `services/adequacy/dtc.py`, `engine_revision.py`. I hold none of them any more.
