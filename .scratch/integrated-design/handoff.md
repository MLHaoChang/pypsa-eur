<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: planning lead, integrated design, 22 December 2026

Branch `claude/reliability-network-spec`. No product code, no PR. A rebase is blocked in this repo: merge.

**Done:** table A (`state.md`), split B (`packages.md`), search check (`repro/joint_search.py`).
**Next:** `spec.md` with the worked example on the campus template, then one issue per package. Coordinator's answer on the split first.

## Read first

`packages.md`, `state.md`, then `../reliability-network/handoff.md` (N1 to N14, P1 to P5) and `../reliability-network/issues/02-judge-one-outage-state.md` (GK GridSpine's conditions 1 to 15). Conditions that are only here follow below.

## Owner decisions of 22 December that the spec must follow

- **RUNTIME-24H-1.** Up to 24 h for the whole chain on large models or combined scenarios. Use the time to remove approximations. A long run is its own job outside the app process: progress per step, estimate before the start, saved steps, resume after a stop, restart or update, cancel at any time, design frozen by fingerprint; one failed state does not discard the rest; other users unaffected. A quick estimate is offered, labelled; only the full run can say "validated". Measure on the campus template and a larger model, with the number of cores.
- **ACCURACY-FIRST-1.** A table of every simplification (copper plate, linear flow, reduced year, selected states or hours, steady state for a dynamic question, average rates, fixed efficiencies): the full model, the reason (missing data, or measured run time above the limit; no third one), the measured effect, what the user sees. One without a reason is replaced. AC in place of linear flow; a full year in the final run. If data are missing, name the data that would allow the full model.
- **Re-dispatch.** Shifting output between running units does not count in the base figure; it is shown separately with what it would solve.
- **SWITCHING-1.** Existing switches count in the base figure. All allowed topologies are tried, AC again on each; best = least load cut, then fewest operations. The time until the switch acts is interruption, unless bridged by UPS or battery energy. Interlocks, fault level with the coupler closed, spare really in service, failure on demand (library, assumed). A tie joins the common-cause risks of both sides. No switch data: no switching, and the result says so. A new tie or transfer switch is an invest candidate.
- **SWITCHING-2** replaces the time rule in SWITCHING-1. A switch has a failure rate in the simulation. It fails: the overload stands. It works: the switching is carried out. Control is remote (default) or manual, with a field for the minutes. Remote: no outage, its time shown but not counted. Manual: interrupts for its minutes unless a UPS or battery bridges it. GK GridSpine has changed its conditions to match (end of the next section). N15 to N17 still rest on a switching time for every switch; GK A2 (7) has been told and must rule on the new form.
- **Switch data** has its own builder ("Switches in the electrical model"); it agrees names and the interface with the planning lead.
- **Second pass, after these rules:** time the whole chain on a campus with at least 8 branches (the coordinator says 10 or more), against 24 h. Run the battery again for each branch state, or show by measurement that this takes more than 24 h (lead 1 below). Every branch or busbar fault has a state before and after switching. Solve the island states by load flow.
- **To come back to the owner:** sites without island data after the N13 measurement, with the third choice "those hours keep today's reading, with the sentence that they had no load flow".

## GK GridSpine (5): conditions 16 to 26 for switching (S2, S3)

Finding: the campus model has no couplers, busbar ties or transfer switches; only `pcc.tie_normally_open`. The switch data are a slice of their own, with a plan sent to it before S2 builds on them (UX for the editor, Security for the file fields).

- 16. Per switch: two ends or sources, normal position, time, automatic or manual, interlocks, failure on demand, rated and short-time current, each with a source label. Missing time, failure or rating: library value marked assumed with a public source, or the switch is not credited and is named. Drafts never invent a switch. Unknown fields and a missing bus are refused. A file without switches gives byte-identical results.
- 17. Each state judged before and after switching; both stored. The switched one counts only if its AC flow holds every limit, with conditions 1 to 11.
- 18. Every position the interlocks allow, up to a stated number of operations with a measured reason. Fixed rule for ties: fewest operations, shortest time, name. If none holds, the smallest cut over all positions, the normal one included.
- 19. Interlocks checked at every step of the sequence. A forbidden parallel is never passed through. Closing onto a live island needs a sync check in the data, else only a dead bus is picked up.
- 20. Fault level with the coupler closed at every bus, by the rule of `campus_fault_levels` and its `judge`, against switchgear and switch. Exceeded: position forbidden. Missing rating: not judged. In an island, island fault levels. Protection that no longer sees the fault is named.
- 21. The failed element is isolated first. A bus or coupler fault takes out both sides. The ledger names the elements whose own fault is modelled.
- 22. Switching time is interruption for the load dead or cut before switching, unless a UPS or battery at that bus has power and energy for the full time; per load.
- 23. The time needs the outage rate x switching time, not `P_b` alone. Unit outages that trigger a switch too.
- 24. Failure on demand splits the state into p and 1 - p; one shared failure for an automatic scheme. The switch out of service is its own branch state, not counted twice.
- 25. Closing the normally open connection tie is such a switching; if the simulation already credits the import, it counts once.
- 26. Tests: two half-loaded transformers (holds), two at 60 % (120 %, does not); an interlock that forbids the only good position; fault level just under and over; a UPS that bridges and one that does not; p = 0 and p = 1; brute force over all positions on the small net.

Under ACCURACY-FIRST-1 it also asks, in the S2 and S3 issues: model the ride-through of a section left with only a battery, or show why it cannot be done (condition 2); repeat the linear cut at the AC solution until it stops changing, and test it against a brute-force smallest cut (S3).

### Changed by GK GridSpine after SWITCHING-2; these replace the text above

17, 19, 20, 21 and 25 stand.

- 16. Data per switch: two ends or sources, normal position, control `remote` (default) or `manual`, minutes for a manual one, failure rate per year and repair time, interlocks, rated and short-time current, each with a source label. Manual without minutes: refused, or not credited by name; never a silent 0. A remote switch takes no minutes. A default control or library failure rate is assumed. The rest of 16 stands.
- 18. Tie-break: least interrupted energy, then fewest operations, then name.
- 22. A remote switch that operates adds no interruption. A manual one interrupts the load dead or cut before switching for its minutes, unless a UPS or battery at that bus has power and energy for the whole time, per load. Manual steps in a row add up; in parallel, the longest counts. The result says that a remote switch's short break is not counted, because load without a UPS can still trip on it.
- 23. Rate x minutes for manual switches only.
- 24. A failed switch gives no relief for that outage. From failure rate to chance: rate x repair time / (8760 h + rate x repair time), as in `BOP_LIBRARY`. A failure found only when the switch is needed is more likely than that: use a test interval if entered, else name the limit. Same event as "switch out of service": counted once. A closed switch that fails under load is a separate branch outage.
- 26, added tests: remote and manual on the same net differ only by the minutes; a UPS lasting just under and just over them; failure rate 0 equals the switched state; two manual steps in a row; a failed switch counted once.

The builder of the switch data must use these field names and definitions; agree them before either side builds.

## GK A2: N15 to N17 and what the 24 h change (for S4)

- **N15.** Switching time is part of the outage state, never on top. Failures per year = 8,760·q/r. `P_sw = q/r · r·(1 − exp(−T/r))`; the rest, `q − P_sw`, is the switched state. The phase is judged on the network before the switch. No phase if the network holds without switching. With two branches out the phase belongs to the one that comes last, weighted by rate. A phase shorter than a step counts for its real length. Bridged only if power and energy cover it.
- **N16.** After a unit failure the phase comes from the drawn event, not also from a formula. A unit already out at the start is no event. None drawn is no proof of none. Small fleets: use the rate, and say which.
- **N17.** Failure on demand: the failed part lasts the whole outage unless sourced data say otherwise; no split where the switch is itself out; several switches multiply; a shared control is a named common cause. T and p_fail are never 0 without saying so. Tests: T = 0 with p = 0, p = 1, T much longer than r; mutants for each.
- **24 h:** enumerate unit states where their number allows (N2; state the limit). Check every state with none, one or two branches out; three or more only by probability in the upper end, with a measurement. Exact battery power in the key (N8). Say whether the charging limits (S5) go into S4. The limits of 60 s and 180 s go. A cap on the number of load flows stays as a guard and is named when reached.
- Results per state carry a rate beside the probability (frequency).

## My leads for the spec

1. **Put branch outages inside the chronological simulation.** P3 shows that adding them afterwards is wrong with a battery, both ways. With 24 h the run can insert each branch outage as an event in the unit paths, weighted by its rate, and dispatch the battery through it. That may also settle N10, S5 and condition 2. Not tried.
2. **Island data.** N13 says the drafts have none. The data-centre, microgrid and hydrogen templates ship an `island_config.json`, and `draft_campus` takes `island=`. My runs, and probably the prototype's, called it without. Check this before measuring N13.
3. **The cost step** can be the project's own solve with unit sizes (`p_nom_mod`, read today by the firm-power rows) and the ruled-out sets as extra rows, so tariff, CO2 and hourly matching apply. Not tried.
4. **More draws near the goal:** 4,000 draws leave ± 1.8 h/yr at a goal of 3.
5. **Grid-code verdict per site type** and finance per template are not in `state.md`.

## Who

Coordinator session_01G7qCume5QucSBEEycvVWxS · GK A2 (7) session_01G7qCum1SXEXYRsTHvfB9zh (replaces 6) · GK GridSpine (5) session_01G7qCujLVwbcA8HkN9LuyoW · second pass session_01G7qCuiRzZPSpyjL1PBgpeB (NOT OK on the network plan, P1 to P5; wants the next version by message with its commit) · UX (63) session_01G7qCunPtuR2hUjVecTMxPV, not contacted yet · chain check E7 session_01G7qCuneF7RWm1CUqECKJgL, asked for its findings, no answer yet · sizing loop now session_01G7qCujLrmKFtfcuTRMBacM · finance gatekeeper: ask the coordinator.
