## Changes proposed in this Pull Request

Engine check finding **E4-35**. Follows #3270 and #3190 and contains both, with what they need, until they are merged. Against #3270 (this shows #3190 too): [compare](https://github.com/MLHaoChang/pypsa-eur/compare/claude/pocket-send-back...claude/storage-carry). It takes engine revision 8.

Where a modelled week stands for the year, the reliability simulation started every week with full storage. An outage or maintenance window that ran from one week into the next found the batteries full again, so too few hours without supply were counted and a site could pass wrongly.

**Now** each simulated copy of such hours is preceded by earlier copies with their own outages and maintenance windows (the run-up). Only the last copy is counted. The counted hours keep the outages they had, bit for bit; the earlier ones are drawn backwards from them, on streams of their own.
- **How long:** five times the longest repair plus what the stores need to refill, and at least twice the repeats after which, with the same outages, it no longer matters whether they started full or empty (at most 1 % of the draws apart). A year at most.
- **What the start can still change** (hours and MWh short from empty less those from full, measured with the final run-up) goes on the upper end of the range.
- **Not settled after a year:** the stores start empty and the result says so.
- **Rare outages:** the extra simulation with a rare outage in every draw has a run-up of its own, because a store settles more slowly after one. Its share is worked out for that length.
- **Maintenance windows:** a copy is preceded by the copies that come before it in the year, with their windows.
- **Several sampled days or weeks in one period** (an imported network can have them; no template does): each has a run-up and a starting level of its own. Before, a battery filled in a summer week helped the winter week modelled after it: by hand 1,773 h/yr where 4,380 h is right.
- Hours that stand for themselves alone, and hubs without storage, are simulated as before.
- Studies with storage and repeated hours that were made before this read as out of date.

**By hand** (each a test; one week for the year):

| Case | Before | Now |
|---|---|---|
| 8 weeks of maintenance, the store runs empty in the third | 0 h | 840 h |
| 5 weeks, 800 MWh at 2 MW short | 0 h | 440 h |
| 3 weeks, 1,008 MWh, just enough | 0 h | 0 h |
| 3 weeks, 700 MWh | 0 h | 154 h |

**Against exact values** (one unit of 12.5 MW, load 10 MW, out every second year for 48 h; 2 million draws, 95 % ranges; the 24 h and 120 h cases are tests with fewer draws):

| Battery | Exact h/yr | Before (200,000 draws) | Now |
|---|---|---|---|
| 4 h | 22.00 | 20.06 ± 1.14 | 21.80 ± 0.39 |
| 24 h | 14.44 | 11.17 ± 0.83 | 14.32 ± 0.32 |
| 120 h | 1.91 | 0.42 ± 0.12 | 1.93 ± 0.12 |

**The nine templates:** measured with each template's recommended pack, 2,000 draws, seed 0, on #3270 with the published failure data of #3101 (`8dbd4935`), before and after this PR with the same random numbers. The range is the study's own 95 % interval.

| Template | Hours short per year, before (95 % range) | After | Verdict |
|---|---|---|---|
| Data centre | 37.1 (30.8 to 43.4) | the same | fail, before and after |
| Data centre, staged | 27.5 (17.1 to 62.7) | 27.5 (17.2 to 66.9) | fail, before and after |
| Microgrid | 1.95 (1.95 to 1.95) | the same | pass, before and after |
| Microgrid, staged | 1.95 (1.95 to 1.95) | the same | pass, before and after |
| Hydrogen hub | 1.41 (0.311 to 2.5) | the same | no goal set, before and after |
| Hydrogen hub, staged | 0.225 (0.0298 to 0.419) | the same | no goal set, before and after |
| Ammonia, staged | 0.343 (0.176 to 0.511) | the same | no goal set, before and after |
| Concentrator, staged | 0 (0 to 0) | the same | pass, before and after |
| Hybrid plant | no figure | the same | none |

The staged data centre also goes from 9,031 to 9,042 MWh short over the horizon. Its study takes 71 s instead of 4: its transformer takes 1,178.5 h to repair, so many earlier weeks are simulated for each counted one, and again for each rare outage.

**The note on long repairs** (from #3155) said that batteries start full again and the figure can come out too low. That cause is gone, so with storage it now also says "The yearly hours stay right on average.", in the normal text colour.

**New sentence on the result**, with several sampled stretches and storage: "The modelled time is 2 separate stretches, and each is repeated on its own. Storage that carries energy from one season to the next therefore helps less here than in reality, so there can be fewer hours without supply than the simulation says. Model a full year to count it in full."

**Limits**
- Each sampled day or week is repeated on its own, so storage that carries energy from one season to the next counts for less than it does. That errs on the safe side, and the result says so.
- The simulation takes longer where the run-up is long. Stop also ends the runs that work it out.
- Where the run-up is not settled by the 1 % rule for a store that matters only in very rare draws, the measured rest is on the range, not in the estimate.
- A battery on the grid side whose Link could take the grid's whole surplus never recharges in the zonal simulation, which offers it only what the Link does not take. It used to start every week full. Now it counts as empty and the result says that it does not refill. This errs on the safe side and is not changed here.

**For reviewers:** new module `services/adequacy/run_up.py` (`make_plan`, `extend`, `copies`, `raised`); `mc_adequacy` and `zonal_mc_adequacy` return `run_up`. The rare-outage lines are looser than before for hubs with storage, because an outage in the run-up can cost counted hours.

**Tests:** `test_adequacy_run_up.py` is new. All reliability tests passed (6,712, 3 skipped) before the last fixes of #3270 were merged in; after them 1,471, 336 and, on this head, 163 and 352 related ones, the 34 QA drivers, the contract checks and the mapped frontend tests. The pre-push script's mapped backend tests and random order were cut off at 10 minutes without a failure; CI covers them.

**Mutants:** the changed lines of `run_up.py`, `mc.py`, `mc_zonal.py`, `rare_outages.py`, `ram_inputs.py` and `engine_revision.py`. Those that showed a gap got a test (series that change over time, a period that stands for itself beside a repeated one, storage switched off, the share of each copy, a hub with only a `Store`). What is left are ties, shortcuts and guards for missing fields.

## Checklist

- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/`.
- [ ] The description is human-written and any AI-generated content is marked. (This text is AI-generated.)

Session: session_01G7qCukHGVUFSaoJMnTKovM

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCukHGVUFSaoJMnTKovM
