<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: planning lead, integrated design, 22 December 2026

Branch `claude/reliability-network-spec`. No product code, no PR. A rebase is blocked in this repo: merge.

**Done:** table A (`state.md`), split B (`packages.md`), search check (`repro/joint_search.py`).
**Next:** `spec.md` with the worked example on the campus template, then one issue per package. Coordinator's answer on the split first.

## Read first

`packages.md`, `state.md`, then `../reliability-network/handoff.md` (N1 to N14, P1 to P5) and `../reliability-network/issues/02-judge-one-outage-state.md` (GK GridSpine's conditions 1 to 15). Conditions for switching: `../reliability-network/issues/03-switching.md`.

## Owner decisions of 22 December that the spec must follow

- **RUNTIME-24H-1.** Up to 24 h for the whole chain on large models or combined scenarios. Use the time to remove approximations. A long run is its own job outside the app process: progress per step, estimate before the start, saved steps, resume after a stop, restart or update, cancel at any time, design frozen by fingerprint; one failed state does not discard the rest; other users unaffected. A quick estimate is offered, labelled; only the full run can say "validated". Measure on the campus template and a larger model, with the number of cores.
- **ACCURACY-FIRST-1.** A table of every simplification (copper plate, linear flow, reduced year, selected states or hours, steady state for a dynamic question, average rates, fixed efficiencies): the full model, the reason (missing data, or measured run time above the limit; no third one), the measured effect, what the user sees. One without a reason is replaced. AC in place of linear flow; a full year in the final run. If data are missing, name the data that would allow the full model.
- **Re-dispatch.** Shifting output between running units does not count in the base figure; it is shown separately with what it would solve.
- **SWITCHING-1.** Existing switches count in the base figure. All allowed topologies are tried, AC again on each; best = least load cut, then fewest operations. The time until the switch acts is interruption, unless bridged by UPS or battery energy. Interlocks, fault level with the coupler closed, spare really in service, failure on demand (library, assumed). A tie joins the common-cause risks of both sides. No switch data: no switching, and the result says so. A new tie or transfer switch is an invest candidate.
- **SWITCHING-2** replaces the time rule in SWITCHING-1. A switch has a failure rate in the simulation. It fails: the overload stands. It works: the switching is carried out. Control is remote (default) or manual, with a field for the minutes. Remote: no outage, its time shown but not counted. Manual: interrupts for its minutes unless a UPS or battery bridges it. Both gatekeepers have agreed the conditions that follow from it.
- **Switch data** has its own builder ("Switches in the electrical model"); it agrees names and the interface with the planning lead.
- **Second pass, after these rules:** time the whole chain on a campus with at least 8 branches (the coordinator says 10 or more), against 24 h. Run the battery again for each branch state, or show by measurement that this takes more than 24 h (lead 1 below). Every branch or busbar fault has a state before and after switching. Solve the island states by load flow.
- **To come back to the owner:** sites without island data after the N13 measurement, with the third choice "those hours keep today's reading, with the sentence that they had no load flow".

## Conditions 16 to 26 and N15 to N17

In their agreed form in `../reliability-network/issues/03-switching.md`; the earlier forms that stood here are gone.

Under ACCURACY-FIRST-1 it also asks, in the S2 and S3 issues: model the ride-through of a section left with only a battery, or show why it cannot be done (condition 2); repeat the linear cut at the AC solution until it stops changing, and test it against a brute-force smallest cut (S3).

## GK A2: what the 24 h change (for S4)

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
