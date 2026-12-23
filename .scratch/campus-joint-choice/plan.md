<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The joint optimisation chooses the campus's electrical assets (E8-21 to E8-24, E8-27)

Status: slice 1 has a GO with conditions (GK GridSpine, 22 December, on 5484b24ac3); slice 2 waits for the owner's two answers

Findings: `claude/engine-check-e8-loops` @978f510ba7, `.scratch/engine-check-2026-12-22/issues/e8-21` to `e8-24`. Direction from the coordinator: one optimisation, accuracy before speed, up to 24 h. The joint optimisation decides by default; the pick need by need is its start value and a named fallback, never "least cost".

## What the code does today

- **The pick** (`campus_invest.select_assets`) chooses each need on its own and escalates it while an AC check fails.
- **The joint optimisation** (`campus_milp.select_assets_milp`) exists, starts from the pick, and returns only points that pass the AC check. On 55 random campuses against every combination solved directly it had the same cost in 48, agreed that none exists in 6, and differed once inside the 0.01 Mvar tolerance. So no new optimiser is needed.
- It runs only when the user presses a button. Without that, the pick goes into the investment case (owner decision of 12 October, "MILP when fresh, else least cost").

It is a loop of linear models around the AC point, so it proves no global optimum. The page may say "the cheapest design the joint optimisation found", not "the least cost".

## Slice 1, engine (`gridspine/static/`, review GK GridSpine, second pass)

**E8-21, `campus_reactive.reactive_need`.** Judge each number of steps by the range the continuous sources can reach with it, from full output to zero, not by full output alone.
- Take the fewest steps whose range touches the band. If none does, the steps whose range comes nearest.
- Two load flows per step count instead of one. Backing off still never goes past zero.
- An hour that a step count brings into the band today keeps that count and its figures.

**E8-22, `campus_invest.select_assets`.** A need without a further candidate no longer stops the others.
- The loop ends when nothing fails, or when no failing need can move.
- Whatever still fails at the end is marked unresolved with its last check, so the list of unmet needs is complete.

**E8-27, `campus_milp`.** When the library has no candidate for one need, the joint optimisation refuses altogether today (`campus_milp.py:502`; hybrid plant and concentrator).
- That need keeps what the site has, is named as not met with the pick's reason, and the rest is optimised.
- Its own limits leave the linear model, but the AC check still reports them. The result then says "not complete": it never counts as a passing design, and its cost is the cost of the needs that are met.

**Tests first.** The 25.2 MW campus of E8-21 (one bank, on, in the band), and the same mirrored for a reactor. The two switchgear libraries of E8-22 give the same bank. Hours that pass today are unchanged. The three campuses of E8-23, and two of the six that wrongly read "could not meet", against the enumeration in the test, which uses neither module. A library without a transformer for one group: the need is named, the bank is still the cheapest that passes, the result is not complete.

## Slice 2, app (service, page, chat texts; review GK B and UX, after slice 1)

- **The study run starts the joint optimisation itself** once the pick is there, as the background job that exists today, with progress and cancel.
- **The investment case takes the joint result.** Until it is there, or once it is out of date, see question 2.
- **Words (E8-23).** The pick reads "chosen need by need", its unmet needs "not met by this method". When the joint optimisation keeps the pick because nothing cheaper passes, the page says it was confirmed. When it finds no design at all, that is the result, with the checks that fail.
- **E8-24.** With `c8_feasible` false: "the choice need by need does not pass, so there is no comparison", without the figure.
- Tests: page tests for each state, service tests for the source of the owner's assets, and the chat tool texts.

## Questions

**For GK GridSpine**

1. **Margin on the banks.** The pick asks the banks for the gap plus 20 %; the joint optimisation asks them only to reach the band in the AC check. That is why one campus fails the first and passes the second. My proposal: the joint rule. The AC check already covers every selected hour and outage, and the owner's margin rule of 6 October is about transformers. If you see a reason for a reserve in Mvar, it belongs in both. This goes to the owner once you have answered.
2. **While the joint result is missing or out of date:** (a) the pick's costs, marked "preliminary, not the cheapest", or (b) no electrical assets in the case, and the case says so. My proposal: (a), since (b) would show a cheaper project than either. Also for the owner.
3. **Run time and results on the templates.** I measure the joint run on each of the nine templates before it becomes the default. The finder saw the same purchases both ways on seven of them, with the staged data centre still running, so I expect no template result to change and list any that does. Is there a site size at which you expect it to fail?

**For the planning lead**

4. The reliability search (P6) also chooses the number of site transformers. My proposal: that number is a lower limit for the joint optimisation, which may choose size and type but not take a redundant unit away. Compliance (P7) then runs on its result. Is that how P6 and P7 expect it?

## Not in this work

A proof of the global optimum. Several hours at once, cables and switchgear in the enumeration: the finder did not cover them; slice 1 adds one case with two hours. The pick's own sizing of the bank for the old transformer stays, because it is only a start value.

## GK GridSpine's conditions (22 December)

**Answers.** (1) The joint rule for the banks. The result names the remaining distance to the band in Mvar, per direction, with its hour. The page says that the study's recommended Mvar is an estimate with margin. (2) The pick's costs, marked preliminary, and also "incomplete" with the needs named when the pick has unmet ones. An out-of-date joint result is never used in the case. The mark goes wherever the cost goes: report, export, chat. (3) No limit in MW; time grows with needs x candidates x hours x outage cases. Also measure a layout with many deployment units, a weak grid where the start value does not converge, and a site of about 100 kW. If a design there passes on the fixed Mvar tolerances alone, file it; no change here.

**Slice 1**
- A. Raising a need that does not cure its check: back to the cheapest candidate with the best result, marked as not met. Test: a transformer group without a candidate that causes a low voltage; no banks bought in vain.
- B. A step count whose load flow does not solve is skipped, and the hour stays when another count solves. Test. The docstring says that a setting that needs the inverters on the other side is not tried.
- C. The PR lists, for the nine templates, hours outside the band whose figures change without coming into it, and the purchases that change.
- D. "Not complete" is its own state. `feasible` stays false, the unmet need's checks are named, and any other failing check counts against the design. The PR lists every reader of `feasible` and `c8_feasible`.
- E. After #3125 a reactive need can be without a size. It has no candidates, takes the E8-27 path and reads "not sized", never "not needed". Test on the merged code.
- F. The joint optimisation crashes on master when the pick has an hour without a solution (`campus_milp.py:586`). #3125's builder fixes it next; land after it.
- G. A stopped, cancelled or capped joint run gives its best passing design with that reason named.
- H. Tests that compare with the enumeration keep literals for cost and choice.

Base slice 1 on master after #3118 and #3125; #3107 and the sizing PR of issue 24 change the same files. A redundant unit is never taken away (question 4, from the grid side).

## Agreed on 23 December

**Owner.** CAP-RESERVE-1: no extra reserve on capacitor banks, 20 % stays for transformers. MILP-FRESH-2: the pick's cost, marked "preliminary", also "incomplete" with unmet needs. Both are built in another PR on top of #3216.

**Base.** Slice 1 is built on #3216 (`claude/every-hour-n1-purchases`): `campus_joint.select_joint` is the joint run. It must accept a round in which only the unmet needs' own checks fail.

**GK GridSpine, conditions for slice 1 on #3216**
- a. A stopped run's design is a joint result only when it was checked at every hour with nothing failing or "not judged". The cheaper of it and the pick (when the pick also passes at every hour) is shown. This replaces condition G where they differ.
- b. "Stopped early, not proven cheapest" goes with the figure on the page, in the report, workbook, chat and investment case.
- c. Only a run that ended by itself removes "preliminary": `summary["finished"]`.
- d. A failing check is matched to an unmet need by asset and check, not by the check's name alone.
- e. A check that is "not judged" rejects the round, whatever asset it belongs to.
- f. A failure that an unmet need causes elsewhere still rejects the round; the answer names both.
- g. Costs are compared only between designs with the same unmet needs.
- h. "Not complete" and the unmet needs are stored in the result.
- Tests: one each for a, d, e and g.

**Planning lead (6), for the integrated run (reliability-network-spec 2348f21c36, issue 08).** The number of parallel transformers, feeders and connections, the rating each needs when the others are out, and the board layout come in as lower limits. The result gives back the full list (number, rating, type, cost) and marks what differs from the input, since the outage simulation then runs again. A "not complete" or preliminary result never leads to "Validated".
