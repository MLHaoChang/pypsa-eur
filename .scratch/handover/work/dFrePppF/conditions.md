<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Conditions and wordings for work that is not built yet

Copied from the builder's notes, so partly in short form. "GK12" is the grid gatekeeper, "GK A2" the reliability gatekeeper.

## Step 2: hourly reactive limits, GO from GK12 (23 Dec), an own PR

- a) mark only studies whose profile has curve/pf AND result has no `limits_rule`; byte-identical test for all others. b) contradicting limits = unmet need; if contradiction at EVERY connection capacity also a warning at upload. c) outages -> CAP-RESERVE-2.
- 1 checks keep OWN code (_q_band_row,_pf_row don't use _q_limits); test both against each other on random hours.
- 2 moving limit at 10 % pf threshold: if power crosses during correction, tighter limit counts; test just above/below crossing with losses.
- 3 correction that doesn't settle = hour without a solution, never "kept".
- 4 zero can lie outside (lower,upper): hour with no exchange needs equipment; test both sides.
- 5 MILP limits from each hour's solved power, renewed every round; only load flow check decides, every hour; its N-1 states keep today's limit, say so in text.
- 6 every-hour shortcut: hour's own limit joins what makes two hours alike; name in list + test change. Hour choice compares need; prove case where largest exchange != largest need.
- 7 list ALL readers of constant limit (`_exchange` in #3281's load pf cases, #3216 supply cases, distance, report + assistant texts): changed or why not.
- 8 nine templates with copied profile (curve+pf): purchases, costs, full-year time in PR.

## CAP-RESERVE-2, the owner's ruling (after step 2)

"Show it, with a switch. In an outage, the reactive exchange at the connection is shown with its distance to the limit in the worst outage, named, without pass or fail; every hour with all equipment running stays pass or fail, and voltages and loading are judged in every outage as before. New setting next to the connection's reactive limits: "Judge the reactive limit during outages too", default off, for connection agreements that ask for it. On: it is pass or fail in every outage, and the search buys what is needed (a second bank included). Changing it makes earlier results read out of date; assistant and report name the setting."

On the solved site WITH the bought equipment. The plan goes to GK12 first, the texts to UX. Example: 18.95 against 18.095 Mvar.

## E4-11 part 2: every stage in the search loops, GO from GK A2 (22 Dec)

1. Take #3170's new head. "Undecided" while any solved row's range still reaches the goal. A row is a clear miss when at least one stage is a decided miss. "Unreachable" needs a clear miss in the strictest and in every other solved row.
2. For the proof of "unreachable", the low end at 2.5 % divided by the number of stages, or show that the figures are not at hand.
3. ONE function decides the worst stage (`_lole_rank`), also for the nearest row and its text. Never rank by the average while naming a stage.
4. A stored "met" on a staged plan must not pass the guided gate: "not evaluated, run it again". Test both loops.
5. Tests: a looser row with an open worst stage under a strictest decided miss is undecided; an own plan that meets the average but misses a stage does not stop the search. The result says which stage set the one cap or margin.
6. E4-13's `metrics["withheld"]` step stays after the verdict per stage.
7. Error split, agreed with GK A2: each judged stage's LOWER end takes 1/(number of judged stages) of the error, the UPPER end stays whole. Count only stages that are compared with the goal. Reason, to be said at the function: "reached" is wrong only if at least one stage truly lies above the goal, and that one must have passed its own whole line; "missed" is said as soon as any stage lies above, so its errors add up. Test: two stages both at the goal (1.239 h each, 1,000 draws, 300 seeds): 6.0 % wrongly missed becomes about 3 %.

Places: `margin_loop_runner`, `coupling_loop_runner`, `mc_loop_runner._goal_block`, `sizing_loop_runner`; also `range_certificate.py`, `range_text.py`, `verdict_line.py`, `headline.ts`, `enough_draws.py`, the feeders of #3317. `rare_groups.Drawn.of_period(k)` and `rare_groups.ends(seen, (low, high))` can be used.
UX follow-ups: `NATIVE_OUTCOME_WORDS` becomes "Goal reached", "Goal missed", "Not decided"; the Reliability row of the Results summary must not show "Not run yet" beside a study's figure.

## E6-19 and E6-20

Open in E6-19: the periods and `_escr`. Largest hour behind the connection: eh_datacenter and its staged form 15.2 becomes 52.5 MW, eh_microgrid 7.5 becomes 8.8, eh_microgrid_staged 10.5 becomes 12.1. Check solves and verdicts before and after on all nine templates, and that transformer losses are not counted twice. Reviews: GK A2 and GK12. Until E6-20 the note says that loads count with 0 Mvar. E6-20 takes the factor from the same function as the project's load flow, marked as assumed and named; ask GK12 whether the value suits the sizing rows.

## The mark of a smoothing battery: wording of UX

- **UX 68 ON THE MARK (E6-18, build only after planning lead's answer):** checkbox right under "Battery role". Label "Smoothing battery". NEVER clear the mark on a role change, never hide a set mark: show the box when role is load side / both sides OR mark is set; if role doesn't fit, under the box: "This battery role takes no smoothing. Set it to load side or both sides, or remove the mark."
  Help: "The sizing counts this battery for the fast load swings of the data centre. Where it may choose the size, it makes the battery large enough to keep flicker and ramps within their limits. Several batteries can share this. A UPS battery usually isn't one of them."
  Note (`_no_smoothing_battery` must list role "both" too, today only load_side): One: "No battery is marked as a smoothing battery. “bess_1” could be one by its battery role. If it smooths the load swing, mark it." link "Mark “bess_1” >". Several: "No battery is marked as a smoothing battery. “a”, “b” and “c” could be by their battery roles. Mark those that smooth the load swing." max five names then "and N more", link "Open “a” >". None: "No battery is marked as a smoothing battery, and none has a battery role that allows it. Add a battery for this, or set the role of one to load side, then mark it." link "Add a battery >".
  Check: Guided + Expert, keyboard (focus on the box); store with own charger/discharger carries the same mark: box on its card too or say there where it comes from; setting the mark makes the earlier sizing out of date; "The app has no setting for this mark yet" gone everywhere. Pictures: card with box light+dark, card with the doesn't-fit line, sizing note with link.

## Optional wording for `BandDistanceLine`

"Calculated with everything in service; outages are not judged. The campus file leaves out reactive power that these loads supply: “cooling” (2.00 Mvar), “IT” (0.50 Mvar). The true distance is therefore smaller when the site supplies reactive power." At most five names. The limit that is not judged may stand in the neutral box too.

## Figures for the PR text of E6-22 + E6-23

Measured with highspy 1.14.0, so measure again. Cover example: 39.8 + 34.84 = 74.64 MW; with 10 MW units k = 3 gives 59.8 MW. Hours a year: eh_datacenter 38.672, 21.661, 22.479; its staged form 22.35, 24.151, 25.951 (2027 now 20.7 instead of 21.6, by the 15 MW connection); microgrid 6.432; staged 6.048, 7.199, 8.35. Data centre template, integrated run: sizes and cost unchanged (46,174,220 EUR), supply that never fails 99.7449 % (was 99.7603 %), because "Protection failure to trip (dc_mv)" goes from 99.9735 to 99.9581 % and the second transformer from 99.9656 to 99.9497 %.
