Closes # (if applicable).

## Changes proposed in this Pull Request

> **Not ready for review.** The head shown here (b7ff320f) holds an older way of counting that must not land. The current work is `claude/gensets-fail-to-start-wip2`, which this branch can be moved to without a force push. It holds master 68114034, #3331 @d4ade06c, #3301 @eea40d94 and #3677 @c38a0868. No verdict given on an older head stands for it. Missing: the rest of the tests, `prepush.sh`, and a fresh OK of all four reviewers. State: `.scratch/handover/work/hvoffYqe.md` on `claude/merge-batches-list`.

The outage simulation knows that a generator set has to start before it can help (finding E4-40, a false pass). It builds on #3656 (assumed failure ranges) and #3331 (count of interruptions).

**The fault.** A diesel that stands still counted as ready whenever it wasn't down. Real ones fail to start now and then, and one cause can take several at once. A site on batteries and gensets could therefore pass with less than it needs.

**Now**
- The simulation starts the sets one by one, in a fixed order, after grid import, wind and sun. A start can fail; the next set is then called in the same hour. 
- **Failed starts come on top of the outage rate.** Replaces: the stated rate stays the total. The outage rate holds everything except failed starts, as NREL counts them (TP-7A40-83132, 2023, pp. 17 to 20). As a part of the rate, more failed starts gave fewer hours short in some cases. The field's help now says "Leave out failed starts here; they are counted separately".
- **Repair after a failed start:** with assumed data at most 37.3 h (NREL, table A-2: all failures of those sets, waits for parts included; no figure for failed starts alone was found), or the set's own assumed repair time where that is shorter. A repair time you enter counts for both.
- **Shared causes**, at a start and while running, by group size (2 to 8 sets of one carrier; above eight, the largest event takes the whole plant and the smaller ones keep the values for 8, and the result says so). A common-cause group of the user's own replaces them.
- **What is assumed:** 0.94 % per start, what NREL advises for well kept standby diesels. The goal must also hold at 1.88 %, the worst ones measured (Marqusee and Jenket 2020, table 3); that is the high end of the second run and stays. The shares of shared causes are those the US nuclear regulator's data give (Idaho National Laboratory, 2020 update). All of it stands in the list of assumptions.
- **Your own value:** "Chance to fail at a start" on a generator. It counts in both runs. Empty means 0.94 % (assumed); only 0 leaves failed starts out.
- **How often each generator starts in a year** stands beside the result, to compare with the site's log. A site that keeps a set running starts less often.
- A shared failure too rare to be drawn often enough has a line of its own in the check on rare outages, so it can't pass unseen.
- A set that failed to start also charges no battery behind a shut connection.
- **A plant of several units** (E4-56) starts unit by unit, and each unit can fail to start on its own.
- **How a study judges both chances.** It runs the plan at the assumed chance, which gives the hours, and again at the worst one. More failed starts never help, so the second run sets the upper end and decides whether the goal is met. The guided loops judge by the worst chance alone, so they don't stop at a plan that the study can't pass.
- **"Not decided" says why and what helps.** When only the worst chance keeps the goal from being met, the certification, its headline and the design review say so and name the two ways on: the chance your own sets have, or more supply. Where the worst chance clearly misses the goal, it says so even if the usual result is still open, since nothing else could turn it into a pass. Where both results are open, it says that the upper end comes from the worst chance.
- "Edit in Expert" on the rows about shared failures opens the common-cause groups.
- Older studies with such sets read out of date (engine revision 19).

**The templates that have generators to start**, hours short per year at the good and at the bad end of the assumed failure data, goal 3 h/yr. Measured over the app's own path (project from the template, its solve, its study), seed 0, on 31 December. "Before" is #3677 @1f63443c, which this branch holds; "after" adds the failed starts.

| Template | Before: good / bad end | After, 0.94 % on top | Bad end at 1.88 % | Verdict, before and after |
|---|---|---|---|---|
| Microgrid | 1.95 (to 2.06) / 14.9 | 1.97 (to 3.65) / 17.9 | 23.0 | not decided, both |
| Microgrid, staged | 1.95 (to 2.21) / 9.1 | 1.96 (to 5.21) / 5.8 | 9.3 | not decided, both |
| Data centre | 18.1 / 107 | 18.1 / 101 | 103 | not met, both |
| Data centre, staged | 18.1 / 111 | 18.1 / 111 | 106 | not met, both |
| Generic site | 5.03 / 36.2 | 5.08 / 38.8 | 31.6 | not met, both |

- **For the owner, a moved figure:** in both microgrids the good end was "reached" and is now "open". Its hours hardly move (1.95 to 1.97), but its range now reaches past 3 h a year, because failed starts of several sets together are too rare to rule out with these draws. The verdict stays "not decided". The study no longer says that the hospital feeder's failure data alone decide.
- "To" is the upper end of the good end's range, which decides whether that end reaches the goal. The lower end is 1.95 in both microgrids.
- A bad end stops after 500 draws (generic site 2,000), as soon as the miss is certain. So its hours are rough, and small differences there are chance: more failed starts never give fewer hours.
- For the staged templates a bad end is that of the period the verdict is about.
- Starts a year: microgrid 261 to 366 per set, staged microgrid 289 to 395, data centre 0 to 38, staged data centre 0 to 111, generic site 1 to 4.

**How long a study takes**, before and after, with other work on the machine: microgrid 34 and 38 s, staged microgrid 220 and 146 s, data centre 30 and 47 s, staged data centre 74 and 119 s, generic site 212 and 541 s. Every case is simulated again at 1.88 %. The longest study found, the staged data centre under the pack for weak grids, takes about 23 minutes instead of 5: its generators run in most hours, and each pass has about 50,900 steps. Hours in which no generator is called take a shorter way, with the same figures to the last bit.

**Next step, not in this PR: more simulated years while the goal lies inside the range.** A study already adds years in steps and stops as soon as the goal is decided; the cap for each case is 64,000. With 256,000 the microgrid's good end goes from "1.97, to 3.65" to "2.00, to 2.32" h a year, so it reaches the goal of 3 h again and the hospital feeder is named as what decides: 426 s instead of 94 s. The staged microgrid gets there with 128,000 ("1.95, to 2.02"), in 58 minutes instead of 4, since the study then also looks for the unit that decides. The verdicts stay "not decided". A higher cap changes figures and run times of all templates, so it gets a PR of its own.

**What the draws can't show** has a fixed share of the error, set before the run: 2.5 % for the average, 2.5 % for everything the draws don't show, half of that for outages of several units and half for rare failed starts. Each run uses its own random numbers.

**Cases with fewer draws** (`range_certificate.case_limits`) are as on master: only the cases that say which unit decides, after the bad end missed and the good end reached the goal, stop at 4,000. A new test checks that whatever they find, the answer stays open.

**Limits**
- Where a feeder's outages make up most of the good case, the result names it and says how many hours come from it ("Of the 1.97 h a year in the good case, 1.95 h come from outages of “hospital_feeder” alone"). A staged plan names the feeder without hours ("Over all periods together, most of the hours short in the good case come from outages of ..."), because the figure beside it is one period's.
- The outage rate counts while a set stands still too. That is on the safe side for a pass, but can make the hours too high. Failures per running hour (1,100 h between failures) and a choice "poorly maintained" (1.65 %) follow in a second, small PR.
- The bad end of the assumed range for diesels (NERC, 12.3 % out when needed) partly holds hours after failed starts, so these count partly twice there. Only the bad end is affected, so it can't cause a false "missed"; a sentence beside the range says so.
- Open until #3404, which lands after this: what a cut-off section has left counts against the site's need, so too few sets may be asked to start in those hours. That errs towards too few hours. #3404 corrects it.
- Starts only to charge a battery are not counted.
- The table of outage states (the check without simulation) keeps the total rate and knows nothing of starts.
- Several cells can be edited at once only in a column the network already has, so the first value has to be entered on one generator.
- The asset-health ledger doesn't take the chance to fail at a start.

The standing note under every simulation no longer says that all outages are independent where units share failures.

**Pictures** (`.scratch/claude-gensets-fail-to-start/shots/`): the two assumptions (dark); the microgrid's certification with the sentence on the worst starts (light); its verdict "not decided" with the reason (light). They still show the old 0.13 % and have to be taken again.

**Found while joining, and fixed:** where a study runs the good and the bad case of assumed failure data, the good case took over the outage rate measured for the bad one (1,146 h/yr instead of fewer than 100 in the test). Each case is measured on its own now. And the study of the microgrid broke off where the usual result was still open for rare failures and the worst chance missed the goal: the reason came from one result and the list of outages from the other. Both come from the same result now, also where batteries are counted either way. The range of the energy not served could end below its start, where chance gave the second run more hours but less energy; each figure is compared by itself now. Hours, verdicts and the template figures were not affected.

**Tests.** The 37 backend test files this branch changes pass (on 6c11d1f8, before #3677 was joined), and after that join the three files about the engine revision, the electric buses and the failed starts. `test_energy_hub_critical_feeder.py`, once left red on purpose, follows the new wording. **Not run on this state:** the full backend and frontend suites and `prepush.sh`. `test_adequacy_maintenance_share` asks for fewer draws than before (`cov_target` 1.0, as its sister test); it checks notes and the number of runs, not figures.

**For a reviewer: three changes to the calculation that keep a study short.**
1. `starts.Run._none_called`: the shorter way above. A test compares each figure of each hour with the long way.
2. `enough_draws._sharpen_last`: where only the allowance for rare failed starts holds back a pass at the last look, it is worked out again for the kinds that are still too rare at that number of draws.
3. `starts.Run._struck_before`: shared failures while running begin as in the long run, so the run-up covers only the repair after a failed start. A test compares it with a simulation step by step.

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
- [ ] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked: this description is AI-generated.

Session: session_01G7qCuivkC63sLKhvoffYqe (took the PR over from session_01G7qCumALoLRn49Kis2Nu95)

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCuivkC63sLKhvoffYqe
