## Changes proposed in this Pull Request

Engine check finding **E4-39**. Follows #3277 and contains it, with what it needs, until it is merged. Against #3277: [compare](https://github.com/MLHaoChang/pypsa-eur/compare/claude/storage-carry...claude/joint-outages-wip). It takes engine revision 9. **To be merged in the same batch as E4-32** (draw on until the goal is decided), see the two microgrids below.

Two units that are each out 1 % of the time are out together 0.9 h/yr. If no simulated year holds such a moment, the study showed 0 h/yr with a range of 0 to 0 and a pass for a goal of 0.5 h/yr.

**Now**, where fewer than 30 simulated years of a period have a shortfall, the upper end of the range is at least the lower of two figures:
1. **Every combination of outages, without storage.** The chance of each combination is worked out for each hour, with shared events, the grid side and the must-stay-on buses. Storage only takes hours away, so the mean is not above this.
2. **What so few short years allow:** the highest chance of a short year that still fits what was seen (Clopper-Pearson, 2.5 % shared among the periods and the moments at which a run may stop) times W. W is what a year gathers on average from an hour in which *everything* is out: units, shared events and the grid, with repairs unfinished from there on. It is the largest value over all hours of the period, with their load, sizes and weights.

- **No jump:** up to 10 short years the figure counts in full, and it fades out until 30. From there on the range of the simulation stands alone.
- **Nothing counts twice:** the new line "several units at once" holds only what the figure has above the range as it is, other rare outages included.
- **Several periods:** the total's upper end reaches the sum of the periods' figures. The range of a sum is narrower than the sum of the ranges, so each period's own end is not enough.
- **The estimate and the lower end never move** (tested).
- **The verdict:** no pass while the figure is above the goal, also where the range alone would allow one.
- **Too much to work out exactly** (more than 10 units with changing output, events or grid links; more than 20,000 output levels): these count at their worst, and the result names them.

**How sure is it:** over all chances of a short year, the upper end is too low in at most 2.5 % of the runs, by the exact binomial formula (tested: the worst case is above 2.0 %, so it is not needlessly wide either).

**By hand** (each a test; one week or day for the year unless said otherwise):

| Case | Figure |
|---|---|
| Two units, each enough alone, 1 % out each | 0.876 h/yr |
| Two of three units needed | 3 × 0.01² × 0.99 + 0.01³ of the year |
| Must-stay-on bus of 5 MW, feeder out 10 %, genset of 3 MW out 10 % | 2.4 h a day, 2.3 MW short on average |
| Grid link out 10 %, shared event 5 % that takes it along | 14.5 % of the time |
| Unit that never fails by itself, taken down with another by an event of 5 %; a third unit out 2 % | 0.1 % of the time |
| Five years of the first case | 4.38 h; the total's end was below it, and 8 of 200 runs passed a goal of 4.3 h, before this was right |

**The nine templates:** measured with each template's recommended pack, 2,000 draws, seed 0, on #3277 with the published failure data of #3101 (`8dbd4935`), before and after this PR with the same random numbers. The range is the study's own 95 % interval.

| Template | Hours short per year, before (95 % range) | After | Verdict |
|---|---|---|---|
| Data centre | 37.1 (30.8 to 43.4) | the same | fail, before and after |
| Data centre, staged | 27.5 (17.2 to 66.9) | the same | fail, before and after |
| Microgrid | 1.95 (1.95 to 1.95) | 1.95 (1.95 to 4.38) | pass → **not decided** |
| Microgrid, staged | 1.95 (1.95 to 1.95) | 1.95 (1.95 to 4.23) | pass → **not decided** |
| Hydrogen hub | 1.41 (0.311 to 2.5) | 1.41 (0.311 to 3.89) | no goal set, before and after |
| Hydrogen hub, staged | 0.225 (0.0298 to 0.419) | 0.225 (0.0298 to 2.98) | no goal set, before and after |
| Ammonia, staged | 0.343 (0.176 to 0.511) | 0.343 (0.176 to 1.78) | no goal set, before and after |
| Concentrator, staged | 0 (0 to 0) | 0 (0 to 0.282) | pass, before and after |
| Hybrid plant | no figure | the same | none |

**The two microgrids:** 2,000 runs of a single week hold no year in which several gensets fail long enough, so the pass was not shown. With 40,000 runs the joint outages of the single-week microgrid come to 0.22 h/yr (95 % range 0.11 to 0.34), so the pass is probably right and more runs show it. E4-32 draws on by itself. `joint_line(..., error=)` takes the error level of each of its looks.

**New sentences on the result:** "Several units rarely fail together: none of the 2,000 runs has a shortfall. The upper end of the range therefore counts what it may add: up to 2.43 h/yr, or more if the fuel runs out during an outage." Where it applies: "What outages of “…” do can't be worked out exactly, so they count at their worst, which can be too much." Where something else withholds the pass as well, such as a Link too small for a battery, that is said first: more runs don't settle it.

**Limits**
- Fuel tanks count as never empty, as in the simulation (E4-43).
- Losses of a feeder on the way to a must-stay-on bus are not counted (E4-34).
- **E4-11** (#3164, a staged plan is judged stage by stage) is not in this branch yet. When it comes in by merge, the line has to stand on each stage as well.
- For a must-stay-on bus the figure is an upper one: it counts the bus and the hub apart.
- Between 10 and 30 short years the figure fades out, so there the end can be slightly below it, as with the simulation's range alone: 3 of 40 runs, by at most 2.4 %. A result close to its goal can still pass wrongly there, by the older rule that one more event as heavy as the heaviest seen has to fit under the goal (5 of those 40 at a goal of 0.8 h, true 0.876 h). E4-32 replaces that rule; both land in the same batch.
- **A site that lives on its battery every night needs many runs.** Both figures leave storage out. Measured on a sound site (0.01 h/yr short, 2,920 h/yr without its battery): the upper end is 92 h at 200 runs, 16.5 at 2,000, 7.1 at 8,000 and 0.92 at 20,000 (9 s). So this needs E4-32, which draws on by itself.
- **E4-38** (a unit's connected hours, a store's `connected`): `joint_outages` does not know them yet. Whichever of the two PRs lands second adds that, with a test.
- With several maintenance plans, or very much to work out, a short year counts as short in every hour. That is too high, never too low.

**Tests:** `test_adequacy_joint_outages.py` is new: hand cases, comparisons with the simulation over random sites, and the exact chance of an end that is too low. A second reader compared 90 random sites (hourly sizes, maintenance plans, shared events, feeders, a grid side, storage, steps of 0.5 to 3 h) with 4,000 simulated years each: the figure was never below the simulation.

> **Correction, 24 December.** The first version of this text said that all tests that use the changed code pass. That was wrong: my run had left files out, and 10 tests failed on b776aa9662. This time every test file that uses the reliability code was run (about 19,850 tests), and those 10 were the only failures. They pass now:
> - **7 tests about feeders and Links inside the hub** (`test_adequacy_hub_parts.py`, `test_adequacy_feeder_cuts.py`) met the new line on sites that live on their batteries. They run without it, or look at the feeder's own line. One fault came to light there: where a pass is withheld for two reasons, only one was said. Now both are.
> - **3 guided runs** (`test_run_profile_h2_hub.py`, `test_run_profile_microgrid.py`): the loop's 500 runs don't show the pass of the hydrogen hub and the two microgrids, so the run stops at "not decided". For the hydrogen hub 20,000 runs give 1.55 h/yr (1.27 to 1.84) against a goal of 2. The tests say so until E4-32 draws on.

After the fixes: every test file that names the changed functions (about 7,900 tests; stopped at its time limit after 7,100 of them, the rest run on their own), the 34 QA drivers, the contract checks. The random-order run was cut off at 10 minutes without a failure; CI covers it.

**Mutants:** the changed lines of `joint_outages.py`. Those that showed a gap got a hand case. What is left are ties, shortcuts for units that never fail, and limits on the work.

## Checklist

- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/`.
- [ ] The description is human-written and any AI-generated content is marked. (This text is AI-generated.)

Session: session_01G7qCukHGVUFSaoJMnTKovM

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCukHGVUFSaoJMnTKovM
