> DRAFT, OUT OF DATE: this branch still stands on the state of #3385 in which failed starts were part of the outage rate. State: .scratch/handover/work/Kis2Nu95.md on claude/merge-batches-list.

Closes # (if applicable).

## Changes proposed in this Pull Request

The outage simulation counts what cables, transformers and converters inside a site lose (finding E4-41, a site looked better supplied than it is). It builds on the pull request for E4-40.

**The fault.** The study added demand up as metered at the load. 10 MW behind a feeder of 95 % counted as 10 MW, although the hub has to give 10.53.

**Now**
- **Every section is netted first.** Its own supply covers its own demand without a loss. Only what is missing crosses the feeder, and costs 1 / 0.95; only what is left over goes back, and arrives as 0.95. A feeder without a way back gives the hub nothing. Netting goes from the ends of the site inwards, so two sections behind the same transformer help each other without paying its loss.
- **Batteries follow the same split:** first for their own section, then for the rest of the site, with the loss on the way. The battery of a section that must stay on waits until the others have given.
- **What counts as a loss:** the efficiency of a Link between two electric buses (converters included) and the resistance of lines and transformers. Heat pumps, chillers and electrolysers convert, they are not losses.
- **Resistance always counts**, at the largest flow the cable can have to carry (its rating, or the larger of what the site behind it draws and sends out), also where the plan was sized without "transmission losses". The result then says so and names the switch.
- **Several ways in.** A way without loss that can fail, or is too small to carry all that may have to pass, counts as one of them, so it doesn't hide the poorer way beside it (60 MW of load, sets of 60.5 MW, the good feeder out 1 % of the year: the 90 % feeder then needs 61.1 MW, so the upper end is at least 87.6 h/yr and the verdict is not "met"). Which one carries the power changes with the outages, so the study is simulated again with all power on the way that loses most, and the upper end of the range covers that. In a loop of up to 8 sections every way is gone through. A larger mesh counts without its own losses at the lower end and with any one cable out at the upper one; the result says so, and that two out at once are not covered. The search loops judge a plan at the way that loses most.
- **A section that must stay on, while it is cut off,** is balanced on its own: its generators and batteries serve it over its own cables, with their losses, and nothing of it counts for the rest of the site. So a 10 MW set behind a transformer of 97 % no longer counts as enough for 9.8 MW. On top, the upper end takes every load in it over the worst way from any of its supplies. The same upper end holds for a section without supply of its own whose remaining feeder carries just the load, and for the other parts of the hub.
- **Which generators are asked to start:** what a cut-off section has left can't leave it, so it no longer counts against the site's need. Before (#3385), a section with 10 MW and a 20 MW set made one of the site's two sets look enough for 30 MW.
- **An import that ends in two places** arrives where the connection that is in service ends.
- **"Not decided" names the cause that alone holds the goal back first**, and failed starts after it. That the goal holds with the assumed chance of a failed start is said only where nothing else holds it back.
- **The check without simulation** (table of outage states) counts the losses at their high end and says so.
- Older studies of a site with such losses read out of date (engine revision 18), and so do studies of a site with a must-stay-on section and generators that have to start. Any other site keeps every draw and figure.

**Checked by hand:** 10 MW behind 95 % need 10.526 MW; with 6 MW of its own supply behind the feeder, 4.211 MW; two ways of 98 % and 90 % give 10.20 and 11.11 MW as the two ends. Simulation, table and the stores' limits agree on the 5 % feeder. On 240 random sites with nested sections and batteries, the simulation is short of exactly what a linear program finds to be the least. The same holds with a must-stay-on section spread over several parts, its feeders all in or all out; with limited feeders the simulation never finds less than the program, except where another part of the site hangs behind the section: there the program doesn't let that part feed the section directly, and the simulation does (one such site worked out by hand gives the simulation's figure). On 120 random sites, every outage state counted out, the table never reads below the truth.

**The ten templates**, hours short per year over the app's own path (project from the template, its solve, its study), seed 0, first look at 32,000 simulated years on both sides. Before: #3385.

| Template | Before | With the losses | |
|---|---|---|---|
| Microgrid | 2.586 (2.48 to 3.14) | 2.594 (2.49 to 3.15) | hospital feeder of 98 %; not decided, both |
| Microgrid, staged | 2.04 (2.03 to 2.29) | the same | no loss between its electric buses |
| Data centre | 18.183 | 18.188 | feeder of 99 %; not met, both |
| Data centre, staged | 18.33 | the same | not met, both |
| Generic site | 4.65 | the same | not met, both |
| Concentrator, staged * | 4.08; 2027 alone 9.46 | the same | not met in 2027, both |
| Hydrogen hub * | 1.96 (1.62 to 2.38) | the same | not decided, both |
| Hydrogen hub, staged * | 2.17 (2.09 to 2.26) | the same | not decided, both |
| Ammonia, staged * | 0.44 (0.39 to 0.58) | the same | not decided, both |
| IPP hybrid | no load, no study | the same | |

\* A goal of 3 h/yr was added for the measurement. A missed goal has no upper end, because the study stops as soon as the miss is certain. Every single period of the staged ones is the same too. Where nothing is lost, a study takes as long as before; the microgrid took 109 s against 70 s, on a machine with a different load, because it runs once more where a section that must stay on loses power inside.

**Not covered, each errs towards too few hours**
- What a Link loses on the way into a part of the hub is not taken from the rest of the hub in the check of these parts (finding E4-34, open, as before).
- In a mesh of more than 8 sections the upper end holds any one cable or transformer out; two out at the same time can lose more (this finding, E4-41; the result says so).

What a section without supply of its own loses inside is in the upper end only, not in the expected hours. **Errs towards too many hours:** two small ways without loss that only together carry it all, beside a poorer one, read "not decided", because each counts as too small. In a ring, what one section has left goes to the next one by way of the reference and pays both ways, and every cable of the ring counts at the flow of all of it. So the lower end can be above the true figure there. In 173 random ring sites 17 missed more MWh than a linear program, 2 of them in one hour of 24 more; none missed less. An import with two ends from a grid that is short itself is split by what each connection can carry: that can count too many hours, never too few (checked against a linear program).

**State.** This branch contains #3368 (E4-38), #3378 (E4-52) and #3385 (E4-40) and lands after them, so the diff shows all four until then; for this change alone compare against the head of `claude/gensets-fail-to-start`. All are joined with #3450, #3299 and #3277; it will take in master once, when the merge lead calls it.

**Tests.** After the join with #3385, 13 test files pass that cover the losses, failed starts, critical feeders, the draws and the run-up; the 174 files run before it had no failure of this change's own. `prepush.sh` shows no failure (its long backend step is cut short). With a piece of the change taken out, `test_adequacy_site_losses.py` fails each time: all losses (28 tests), resistance (6), the way that loses most (11), what a cut-off section loses inside (2).

**A data centre whose connection is full at the weekly peak** (a test site: one small genset, a large battery) goes from 52.3 to 59.4 h/yr. With the grid connection and the transformer at 100 %, both engines give the same 50.8 h, so the 7.1 h are the losses.

**Values from a file.** Damaged values of resistance, size, type, tap and voltage, and names with a broken character, end no study.

**Large grids.** The walk through a meshed grid took minutes with 200 buses and more. Steps that are alike are gone through once now, and wide grids as a shortest-way search: 400 buses with a year of hours take 3 s, with the same shares. Past a fixed effort (a wide grid whose losses change every hour) the upper end counts at least as much as any way can lose, and a note says that the goal can stay undecided there.

**After the join with #3485 (battery order, E4-60).**
- The parts behind a feeder with losses follow the new order: the battery more likely to be no help in a failure covers the planned use first. Within each turn a part's own batteries still serve it before the others do, since that loses least.
- Fixed, a fault of this change: with time steps longer than an hour, what came after a change inside a step (a battery running empty) counted the parts' need as already covered, so too much energy was missing (81.3 instead of 80.4 MWh in the test). Hourly models were not affected. `test_a_battery_that_runs_empty_inside_a_step_leaves_the_board_its_need` in `tests/test_adequacy_battery_relief.py` catches it: without the fix it fails with steps of 2, 4 and 8 h.

**After the join with #3331 (count of interruptions).**
- The simulation with losses passes on what each section behind a feeder still lacks and what it could give back, so the critical load is counted there too (`test_interruptions_of_a_section_behind_a_feeder_with_losses`).
- Not in it, and said beside the count (`LOSSES_NOT_IN_IT`): how often a rare outage could interrupt the load, and what cutting other load saves, are worked out without the losses. No study uses the count yet.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked: this description is AI-generated.

Session: session_01G7qCumALoLRn49Kis2Nu95

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCumALoLRn49Kis2Nu95
