<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off, 22 December 2026

No code is written and no PR is open. `spec.md` covers the assessment only. It was written before three further owner messages, relayed by the coordinator the same day, which the next version must cover:

- **RELIABILITY-OPT-1.** The end goal is an optimisation: least total cost for a chosen index (LOLE, EENS, outage frequency, outage hours of the critical load), over all outage types, generation, storage and network assets together, with the cost curve and its knee. The certified figure always comes from the full outage simulation with load flow. Method compared on a small network with a brute-force optimum; common random numbers between candidates. Six steps: wording; assessment; contribution per outage type; one goal; the curve and several goals; report, finance, chat.
- **INTEGRATED-GOAL-1.** Three parts: goal setup (Guided and Expert, one stored definition, capex by default), the chain on one shared version of the design, one integrated result. Reuse `routers/study_chain.py`, `coupling.py` and the loops. Include one worked example on the campus template. UX reviews the first and third part before code.
- **GOAL-COST-CO2-1.** Cost paths over time per technology, fading that reaches dimensioning and reliability, and sustainability goals per campus (CO2, carbon price, renewable share, hourly matching) beside reliability.

Each message asks to reuse: `frontier.py`, the margin loop, `sizing_loop.py`, `common_cause.py`, `campus_invest.py`, `campus_milp.py`, the CO2 goal, hourly matching, the multi-objective front. None of these was checked for this purpose yet.

What changes in `spec.md`: slice S7 (reinforcement chosen by hand) is replaced by the optimisation. Outage frequency as an index conflicts with section 1, which weights branch states by probability and gives no frequency; it needs a frequency-and-duration term per branch state.

**Interfaces with the reliability engine fixes** (branch `claude/reliability-engine-fixes-1`): `MCInputs.step_h` is the hours per step, shape (H,), None at 1 h; `transition_probs(step_h=)`; `_simulate_blocks` still returns per-draw LOLE and EUE per period; `sample_capacity` returns float64. The function for the upper end of the range (E4-04) has no name yet.

## GK A2 (6) verdict on the spec @1997e0e2b6, 22 December

**S1: GO. Direction of the design: yes. S4: not yet; send its plan again with N1 to N12 answered in the spec.** S2 and the cut in S3 are GK GridSpine's; the benchmark is GK A2's too. GK A2 read the spec and code, and ran nothing.

Exact branch probabilities (agreed for mean LOLE and EENS):

- N1. Convergence, event count and the E4-04 rule run on the state with no branch out, separately; the branch part is added after. In one number, "no shortfall seen" is never true and the run converges at once.
- N2. The E4-04 bound proves the copper plate only. For the network, bound the unit states never seen, or enumerate the unit states of small fleets. Say which. One function owns the upper end.
- N3. Per-draw values no longer show how a real year varies. List the readers of the draws themselves (heaviest draw, `event_hours`, percentiles); they must not use them.
- N4. The branch chain is independent of the units. Name and handle a branch whose failure is already in a unit's rate, or in a common-cause group with a unit.

Stop rule (agreed in principle):

- N5. Unchecked hours are added per draw, before the range is formed; for EENS at the hour's full load.
- N6. "1 % of the year's result" needs an absolute floor. Limit the number of load flows, not the time; a time limit may only end as "not decided".
- N7. Not-judged hours are their own line, outside the 5 %, and never cause a fail alone. GK A2 supports owner question 2 (a).
- N8. The state key misses battery power, so 1,260 pairs is not S4's count. Put it in the key, or solve once at a value shown to be unfavourable. Measure again on the data centre and a staged project.

Double counting (not yet agreed):

- N9. Section 4 contradicts itself: the import transformer is "never enumerated", yet uses its own data instead of the Link's rate, which may hold the grid's own failures. State per case what is simulated and what is enumerated, with a small network worked out by hand both ways.
- The unit paths must be the study's own: `sample_unit_states` takes no planned outages, the study draws in batches with their own seeds, and sampled feeders have their own paths. Test: rebuilt states give the study's LOLE and EENS bit for bit, with maintenance, a common-cause group and a sampled feeder.
- Skipping `compose` must not empty today's critical-load figures and rows, per period included (#3080). List them.

Others:

- N10. The test for "depends on charging" looks back over the whole outage; a branch that cuts off a generator also leaves less to charge with. Not excluded means not judged. Test with a battery the branch outage would have kept empty.
- N11. RBTS cannot show that line limits work: the prototype without limits already gives the published result. Find out what the papers assumed (ratings, flow, shedding rule), then add a case where limits decide, and a mutant "limits off" that goes red. Also: the benchmark redispatches freely, section 3 does not. Say which definition LOLE counts, and say so in the text if redispatch could have carried the load.
- N12. S4 returns the states with probability, cut and cause, not one LOLE. Frequency follows from the same enumeration with the branch rates, so it reads "not reported yet". The state list must be able to take a common-cause group of branches later.

Spec questions: 4 and 5 yes. 6 to 8 are GK GridSpine's; GK A2's view: 6 held as before the outage; 8 count it, and list every template whose figure moves.

S1 conditions: the sentence is true for each reader (class B sweep: Link limits only); one function in one module, worded from a fact about the run, so S4 can switch it; covers panel, study report, xlsx, chat, front, loops and capacity credit, with anything left out named; no fingerprint, stamp or evidence hash moves; older results get the sentence when read, tested with a file master wrote. Overlaps: #3057, #3060, #3079, #3085, #3092. Reviews: GK, UX, second pass.

UX has approved words for fewer places than this (`issues/01`): ask UX for the workbook, front, loops and capacity credit.

## Owner messages after the plan: INTEGRATED-DESIGN-1, 22 December

The owner answered Q1 to Q3 (see `spec.md`, Open questions) and confirmed the whole concept, "the same concept should apply everywhere". Relayed by the coordinator:

1. **Goal:** cost (capex by default, lifetime as an option), reliability, sustainability, other limits.
2. **Baseline:** the site as it is or as first dimensioned, without upgrades (transformer, battery, backup units, UPS, cable), and its reliability with load flow of the outage states.
3. **Invest:** the least-cost upgrades that reach the goal within all limits, side by side with the baseline: index before and after, cost of the step, what each asset gives, the curve between.
4. **Final step, grid compliance** on exactly that design: the site's defined grid-code checks, run with its defined control strategy (droop, reactive mode, ramp, grid-forming, load steps). A failed check goes back into step 3 as a limit, or the result names it and what would solve it. No "validated" without it.
5. **One integrated result and report.**

It applies to all site types (data centre, microgrid, hybrid plant, heat, hydrogen or ammonia), Guided and Expert, single and staged. Name what each type lacks today.

Order of work the coordinator asked for, none of it started:

1. List which of steps 1 to 5 exists, per engine, with file and function, and where the hand-over breaks. Source: the README and area files in `.scratch/engine-check-2026-12-22/` on branch `claude/coordinator-v104-1797911074`.
2. Propose a split into packages for several builders in parallel, with files per package. **Send that split to the coordinator first**; it opens the sessions.
3. Write `.scratch/integrated-design/spec.md`, covering RELIABILITY-OPT-1, INTEGRATED-GOAL-1, GOAL-COST-CO2-1 and INTEGRATED-DESIGN-1, with the network plan as one part.

Second pass for both plans: session_01G7qCuiRzZPSpyjL1PBgpeB. Step 1, the wording (`issues/01`), may go on now.

## GK GridSpine (5) verdict, 22 December

Plan GO for S2 and S3 with 15 conditions, copied into `issues/02-judge-one-outage-state.md`. They change section 3 of the spec (taps act, island band, dead buses, structured island reasons). It also corrected the measured table in the spec.

## Later additions, 22 December

GK A2 (6), after GK GridSpine's verdict (no conflict seen with N1 to N12):

- N8, extended: the new measurement also counts branch states and the pairs with the grid out.
- N13. None of the data centre, hydrogen hub and microgrid drafts has island data, so all their grid-out hours would be not judged. Measure per template: not-judged hours a year against the goal, and the verdict today and after. If shipped templates lose their certificate, the owner question must say so. Offer a third choice: without island data, grid-out hours keep today's reading, with the sentence that they had no load flow.
- N14. The result keeps the causes apart: power short, limit broken, no grid-forming source, unit that cannot start in time, over the limit only by losses, not judged, not checked. An hour with several causes counts once in the total.

GK GridSpine (5), which definition LOLE uses (also in `issues/02`).

## Second pass (session_01G7qCuiRzZPSpyjL1PBgpeB): NOT OK on `spec.md` @7eb538c4, 22 December

Step 1 can start. It ran the three repro scripts and agrees with N1 to N12; these points come on top. **None is answered yet, except the table in P1.** Send it the next version by message, with the commit.

- **P1. Grid-out states counted as judged.** The table is corrected since. Run to the end, the data centre has 1,115 load flows and 145 grid-out pairs (0.29 % of draw-hours; at most 99.71 % covered). All 145 data-centre pairs short of power are grid-out pairs, so the load flow has judged none of the hours that make up LOLE there. Measure the island load flow: it decides the result.
- **P2. "AC for every state is affordable" is not shown.** The campuses timed have 1 or 2 branches, and only the state with no branch out was timed. 10 branches, up to two out: 56 x 1,115 = 62,000 load flows, about 38 minutes at 37 ms, against 60 s in Validation 5. Time a campus with at least 8 branches, with two-out states and the cuts of 3.5, and report how many load flows the 5 % rule needs.
- **P3. "Unbiased" is false with a battery, both ways.** Drop the claim or limit it to sites without storage; say per branch which way the error goes; add a hand case for both.
  - Too high: 10 MW load, a 10 MW genset behind a branch, a 10 MW / 40 MWh battery. The simulation never lost the branch, so battery power is 0 and 10 MW counts as short from the first hour, though the battery carries 4 hours.
  - Too low: the branch has been out for days and the battery would be empty, but the simulation still gives it power. A branch that makes the battery discharge earlier is as unsafe as one that limits charging.
- **P4. Classes left out and not named:** switchgear or a busbar that takes out several branches, a breaker that fails to open, planned outage of a branch. On a 2N site, one transformer in maintenance with the other failing can outweigh two forced outages. Each class gets a state with a probability, or is named in the result as not counted. Section 4's table gets a switchgear row.
- **P5. The upper end cannot rank candidates.** Two designs closer than the unchecked rest differ by where checking stopped. Compare on the same draws, branch states and checked set, or call them equal inside the rest. Test: the same design twice, once with an asset that changes nothing, must tie.
- **RBTS:** its figures match the prototype's (0.97607 %, 0.94731 % without limits, 0.94850 % with line 1-3 at 102 MW). Agrees with N11.
- **Not checked by it:** the `campus_milp` cut, the voltage bands, staged projects, the papers.
