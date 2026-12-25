# Must-stay-on loads and storage: notes for the sessions that go on (24 December 2026, 22:30 UTC)

By the owner's rule, new packages go to fresh sessions. This page is what they need. Nothing here is a PR; the tip of
this branch only holds notes and tools, so never merge it.

## Where the three PRs stand

| PR | Branch, head | Revision | State |
|---|---|---|---|
| #3270 (E4-28, E4-29, E4-37) | `claude/pocket-send-back` @65e9d9d9 | 9 | both technical OKs; on batch 37 @5b13b9d2 |
| #3277 (E4-35) | `claude/storage-carry` @27c0f8e2 | 10 | on #3270; in review |
| #3299 (E4-39) | `claude/joint-outages-wip` @bac4d697 | 11 | on #3277; in review; lands only with E4-32 and #3230 |

Start from the newest of these heads, or from master once they are in. Tell the issue 04 session
(`claude/outage-frequency`) every new head of `claude/storage-carry`; never rewrite that history.

## Package 1: E4-34 and E4-36, losses on the way in and batteries behind a Link (revision 17)

- State: `claude/link-charge-wip` @2a224979, built and tested, but from before batch 33, batch 37 and the stage verdicts.
  It still says revision 15. Text of the PR: `pr-texts/pr6.md`, with places marked `@@` to fill.
- Merging #3299 @bac4d697 gives conflicts in `mc.py`, `engine_revision.py`, `test_adequacy_joint_outages.py`,
  `test_adequacy_pocket_send_back.py` and `test_reliability_engine_revision.py`.
- **The hard part is `mc.py::_PocketRun`.** Since batch 37 the hub's shortage goes to the batteries in one or two passes
  (`_passes`): all batteries serve the planned part, those with a stated control the rest. Both passes must use up the
  same power per battery (`left`), the same way back (`give`, `ways`) and now also what the Link in front of a battery
  still carries. Both engines have it twice: `dispatch` for whole hours, `flow` within a step.
- **`planned` is worked out bus by bus.** The Link's limit and the losses on the way in belong into `_as_built` too, or a
  site with nothing out looks as if something had failed and its battery is held. Test it with two buses: a mistake there
  can't be seen with one.
- A battery behind a Link in the hub also changes `run_up` (it refills slower; the series of the Link must be repeated in
  `run_up.extend`) and `joint_outages` (without storage nothing changes, but the losses on the way in do).
- Then: each stage of a plan (`by_period`), the nine templates before and after, two-axis review, faults put in, PR.

## Package 2: E4-45, two must-stay-on buses with a Link between them

- Issue: `.scratch/engine-check-2026-12-22/issues/e4-45-two-must-stay-on-buses-tied.md` on the coordinator's branch.
- Today the study stops with "feeder tie is in two pockets". Two buses with a Link both ways that back each other up are
  an ordinary data centre layout.
- Every pocket is on its own in `_PocketRun` today; `split`, `planned`, `_back` and the feeders' streams
  (`_pocket_cuts`, one per pocket and feeder) take one bus at a time. The tie needs one outage path and one size, used
  once for both sides. What a bus gives the other is only what is left after its own load.
- Also to follow: `critical_feeders` (rows and closed form), `hub_parts` (parts with both buses), `rare_outages`
  (`_feeder_cuts`), `joint_outages` (`_Period.pockets`). Three buses in a ring at least refuse with a clear reason.
- After package 1, since both change the same class.

## Package 3: issue 32, slice 2, a full year of hours

- GK A2's conditions: per load a stated peak or energy is kept; one clock for all series; the weekdays of the series for
  tariffs and maintenance; interior point with crossover, or equal within 1e-6 on one staged year; the 52-week proof
  year also gets a run-up.
- The first PR that calls `year_basis.read` on a saved project goes to Security (15), who has given its conditions.
- Lone full-year solves, one at a time, with peak memory: microgrid 8 s, 1.0 GB; H2 49 s, 1.1; data centre 14 s, 1.2;
  staged data centre 29 min, 3.0; staged microgrid 76 min, 5.3; staged H2 106 min, 3.0. Open: ammonia, concentrator,
  hybrid.

## E4-60, batteries that take turns within one outage (stays with this session)

- First part: #3415, a refusal in batch 37 (`battery_relief.refuse_unknown_order`). The fault comes from #3126.
- It also happens when all batteries have a control and one doesn't start.
- Full rule, engine revision 27, GK A2's order, fixed beforehand and used in every hour, failure or not: batteries without
  a control carry the planned part first, then those with one by their chance not to start, highest first; equal ones
  share by MW, and when one is empty the others take its share. In a draw in which every control starts, today's order
  by level stays among them. One that doesn't start gives its planned share and nothing more.
- Once per study a run with nothing out: if more is missing there than with today's order, the study keeps today's order
  and reads "not decided".

## Learned the hard way

- **Compare the tests per file with both parents before each push** (`tools/names.py <worktree> <parent> ...`). A merge
  here once cut 27 tests off a file and nobody's run showed it.
- **Two buses, not one**, in every test of `_PocketRun`.
- A test with a unit whose outage chance is 0 never takes it out, whatever the outage paths are set to.
- Tests on the shipped microgrid with few draws read "not decided" since #3299. That is right until E4-32 draws on.
- The table of the nine templates was measured before batch 37. Measure it again on the head of the next PR.

## How to measure and test

- `measure/run1.sh <pb|su|jo> <templates>` and `measure/tab.py <before> <after>`: the nine templates, recommended pack, 2,000 draws, seed 0.
- `tools/groups.sh <worktree> <workers>` runs every reliability test file in groups of eight and goes on where it was
  stopped (a background command ends after two hours); `tools/pre.sh <worktree> <base>` runs the pre-push script, the
  packaging, hourly and report-limit tests and the QA drivers. Set the paths at the top of both.
- Choose the wide tests by content, never by file name: `grep -lE "adequacy|eh_study|energy_hub|integrated_design|reliab|margin_loop|lole|coupling|harness_run|run_profile" tests/test_*.py`; in three parts about 1 h 50 min.
- `measure/loop-plans-plugin.py` logs each plan a loop judged, with and without #3299's line.
