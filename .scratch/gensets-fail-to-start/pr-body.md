> DRAFT, OUT OF DATE: figures and the 0.13 % are from before failed starts came on top of the outage rate (31 Dec). State: .scratch/handover/work/Kis2Nu95.md on claude/merge-batches-list.

Closes # (if applicable).

## Changes proposed in this Pull Request

The outage simulation knows that a generator set has to start before it can help (finding E4-40, a false pass). It builds on the pull requests for E4-38 and E4-52.

**What users will see first:** the microgrid, simulated 256,000 years, reads **2.59 h/yr (2.48 to 3.14)** against a goal of 3 h/yr and stays not decided: with the worst start chance measured it would be 3.0 h/yr. Without this change it reads 2.16 (2.05 to 2.42).

**The fault.** A diesel that stands still counted as ready whenever it wasn't down. Real ones fail to start now and then, and one cause can take several at once. A site on batteries and gensets could therefore pass with less than it needs.

**Now**
- The simulation starts the sets one by one, in a fixed order, after grid import, wind and sun. A start can fail; the next set is then called in the same hour. A set that failed is down for its usual repair time.
- **The outage rate stays what it says.** Failed starts, shared failures and failures while running add up to the stated rate of the set, measured on a first run with its own fixed random numbers. If failed starts alone exceed it, the result says so.
- **Shared causes**, at a start and while running, by group size (2 to 8 sets of one carrier; above eight, the largest event takes the whole plant and the smaller ones keep the values for 8, and the result says so). A common-cause group of the user's own replaces them.
- **What is assumed:** 0.13 % per start, the average of the best kept standby diesels measured. A pass must also hold at 1.88 %, the worst ones measured (Marqusee and Jenket 2020, table 3). The shares of shared causes are those the US nuclear regulator's data give (Idaho National Laboratory, 2020 update; it counts how many sets one event took, spread evenly over the sets). All of it stands in the list of assumptions.
- **Your own value:** "Chance to fail at a start" on a generator. 0 leaves failed starts out, and then every draw and figure is what it was before.
- A shared failure too rare to be drawn often enough has a line of its own in the check on rare outages, so it can't pass unseen.
- A set that failed to start also charges no battery behind a shut connection.
- **A plant of several units** (E4-56) starts unit by unit, and each unit can fail to start on its own.
- **How a study judges both chances.** It runs the plan at the assumed chance, which gives the hours, and again at the worst one. More failed starts never help, so the second run sets the upper end and decides whether the goal is met. The guided loops judge by the worst chance alone, so they don't stop at a plan that the study can't pass.
- **"Not decided" says why and what helps.** When only the worst chance keeps the goal from being met, the certification, its headline and the design review say so and name the two ways on: the chance your own sets have, or more supply. Where the worst chance clearly misses the goal, it says so even if the usual result is still open, since nothing else could turn it into a pass. Where both results are open, it says that the upper end comes from the worst chance.
- "Edit in Expert" on the rows about shared failures opens the common-cause groups.
- Older studies with such sets read out of date (engine revision 17).

**The ten templates**, hours short per year over the app's own path (project from the template, its solve, its study), seed 0, first look at 32,000 simulated years on both sides. Before: the branch of E4-52, so the difference is this change alone.

| Template | Before | After | Goal of 3 h/yr |
|---|---|---|---|
| Microgrid | 2.16 (2.05 to 2.42) | 2.59 (2.48 to 3.14); 3.00 at the worst chance | not decided: before for want of solar and wind failure data, now also because the worst chance ends at the goal |
| Microgrid, staged | 1.98 (1.97 to 2.02) | 2.04 (2.03 to 2.29); worst period 2.13 (up to 2.74) | not decided for want of solar and wind failure data, both |
| Data centre | 18.09 | 18.18 | not met, both |
| Data centre, staged | 18.22 | 18.33 | not met, both |
| Generic site | 4.64 | 4.65 | not met, both |
| Concentrator, staged * | 4.08; 2027 alone 9.46 | the same | not met in 2027, both |
| Hydrogen hub * | 1.96 (1.62 to 2.38) | the same | not decided, both |
| Hydrogen hub, staged * | 2.17 (2.09 to 2.26) | the same | not decided, both |
| Ammonia, staged * | 0.44 (0.39 to 0.58) | the same | not decided, both |
| IPP hybrid | no load, no study | the same | |

\* A goal of 3 h/yr was added for the measurement. A missed goal has no upper end, because the study stops as soon as the miss is certain.

**A study takes longer**, since it is simulated again at the worst chance. Whole study, two running side by side: microgrid 70 s instead of 15, staged microgrid 205 instead of 135, data centre 39 instead of 25, staged data centre 170 instead of 138, generic site 148 instead of 95; the others take as long as before.

**Limits**
- Open until #3404, which lands after this: what a cut-off section has left counts against the site's need, so too few sets may be asked to start in those hours. That errs towards too few hours. #3404 corrects it.
- Starts only to charge a battery are not counted.
- The table of outage states (the check without simulation) keeps the total rate and knows nothing of starts.
- Several cells can be edited at once only in a column the network already has, so the first value has to be entered on one generator.
- The asset-health ledger doesn't take the chance to fail at a start.

The standing note under every simulation no longer says that all outages are independent where units share failures.

**Pictures** (`.scratch/claude-gensets-fail-to-start/shots/`): the two assumptions (dark); the microgrid's certification with the sentence on the worst starts (light); its verdict "not decided" with the reason (light).

**State.** This branch contains #3368 (E4-38) and #3378 (E4-52) and lands after them, so the diff shows all three until then; for this change alone compare against the head of `claude/load-without-connection`. All three are joined with #3450, #3299 and #3277; it will take in master once, when the merge lead calls it.

**Found while joining, and fixed:** where a study runs the good and the bad case of assumed failure data, the good case took over the outage rate measured for the bad one (1,146 h/yr instead of fewer than 100 in the test). Each case is measured on its own now. And the study of the microgrid broke off where the usual result was still open for rare failures and the worst chance missed the goal: the reason came from one result and the list of outages from the other. Both come from the same result now, also where batteries are counted either way. The range of the energy not served could end below its start, where chance gave the second run more hours but less energy; each figure is compared by itself now. Hours, verdicts and the template figures were not affected.

**Tests.** 18 test files nearest to this change pass, among them failed starts, critical feeders, the certification and the solved templates; `prepush.sh` shows no failure (its long backend step is cut short, CI runs it in full). New tests cover the broken-off study and the reason that is given. Three older tests were written for a few thousand draws; they expect what the study finds now that it draws until its goal is decided. Hand cases for units that fail apart set the new chance to 0 and keep their old figures. 459 test files over the reliability code ran: one failed, the list of fields the form can write before their column exists, and led to a fix ("Edit" on the shared failures now opens the common-cause groups). It passes with the fix. The whole frontend suite passes (14,363 tests).

**Values from a file.** The form takes a chance from 0 to below 1. A file could carry another one, and a negative chance made the result look better. A study now refuses it and names the generator, as it does for an outage rate.

**After the join with master.**
- The periods of a staged plan share the extra runs with more failed starts; each one made them again before. No figure changes.
- Where several units out at once hold a goal open, the text says that failed starts keep it from being worked out exactly, and to check how often the generators fail to start. It used to say that there were too many combinations of outages.
- The generic site with generators that may fail to start stays open. Its reason in the test is now this one: the last 8,000 of the 16,000 years are drawn at once, not in two parts, so they are other random years.

**After the join with #3331 (count of interruptions).**
- The count has a year before it where a set can still be under repair, as it has for a battery. Interruptions by failed starts are tested against the hours of the same draws.
- The upper end says that it takes it that the generators start in an outage too rare for the draws (`STARTS_NOT_IN_IT`).
- `_PocketRun.lacks` was the name of two things after the join; the one for the sets is `must_give` now.
- Not in it: `interruptions` runs at one chance of a failed start. No study uses it yet; whoever holds a goal against it has to ask at both chances (`start_range`), as for the hours.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked: this description is AI-generated.

Session: session_01G7qCumALoLRn49Kis2Nu95

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCumALoLRn49Kis2Nu95
