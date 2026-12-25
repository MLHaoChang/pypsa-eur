<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 47 PSS/E system-event cases and channels

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 07, 26
Size: L
Wave: W4
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Today the PSS/E pack tests plant compliance at the point of connection. A data-centre microgrid also needs system events. Add these event types to the script writer, each with its own dispatch-point case file:

- unit trip and BESS trip;
- load step and sub-second load playback (from 06 and 07);
- islanding by opening the connection branch;
- internal bus faults with clearing.

Add output channels for machine angle and speed, electrical and mechanical power, field voltage, bus frequency, and BESS P and Q.

## Acceptance

- Each event type produces a script that compiles (syntax test) and a case with its dispatch point
- Channel lists match the contract and appear in `manifest.json`
- A load-playback case reads the series from issue 07 and the file hash is in the manifest
- Existing battery cases are unchanged (golden test)
- Packs carry the chain fingerprint

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`gridspine/handoff/psspy_scripts.py` (`EVENT_CALLS`, `CHANNEL_CALLS`), `test_battery.py`, `psse_pack.py`

## Guided / Expert surfaces

- Guided: not shown; case list reaches Guided through issue 28
- Expert: event list and channel list in the case view

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

GK A (65) plan GO for the slicing and PR1, 2026-12-22, conditions recorded verbatim:

> Q1 → (a), with D6. PR2 gets its own plan check against D9. PR3 is GK B's.
>
> D1 (bases, GK A (61) 3): a channel is converted to MW or Hz only on a base you can cite from public PSS/E documentation (API or Program Operation Manual: PELEC on SBASE, PMECH on MBASE, the bus frequency deviation in pu of the base frequency). A recalled base is not a conversion. Until it is cited, the channel is written in pu with "base unverified" in its contract row, and no MW column. Codes stay in UNVERIFIED as today. A wrong base scales a result by MBASE/SBASE silently, so pin each factor with a hand case where SBASE ≠ MBASE (you have 100 vs 25, keep it).
> D2 (targets bound to the RAW): every target (bus number, machine id, branch I/J/CKT, load id) is validated against the RAW the case runs on, using raw_writer's own numbering (branch_ids, bus numbers), never names. In PR1, where the RAW is not written yet, SystemCase carries IDs and a validator takes the ID sets. In PR2 a case whose target is missing from its dispatch point's RAW refuses by name. An islanding branch must be a branch that exists, with its CKT.
> D3 (load step semantics): the script states which load part it changes. load_chng_5 on PL after conl changes the constant-MVA part, so write the conl split the script uses, in the case row and the README. A step on a load that conl made 0 % constant-MVA is still a step of step_mw in constant MVA, and is said so. A load id that is not in the RAW refuses (D2).
> D4 (playback): it is a zero-order hold (PL set, then run to the next sample), stated in the README and the case row. Refuse samples spaced finer than the run's time step, or more than a stated cap of stops, so a long series never becomes a script that cannot finish (GK A (47) search-loop rule: tiny, huge, inf and NaN refuse promptly). delta_mw is relative to the dispatch point's load, and in PR2/PR3 the series must come from the same window and dispatch point as the RAW (the manifest binds both).
> D5 (fault): units, base kV and Zf are cited (D1 rule). duration_s > 0, T_EVENT + duration_s < t_end, and the clear_branch exists (D2). The fake-psspy test checks clear at exactly T_EVENT + duration and the branch trip at the same stop.
> D6 (Q1 (a) guard): check_script allows only open(join(HERE, <declared name>), 'r'). Refuse other modes ('w', 'a', 'r+', 'rb' unless you declare binary), undeclared names, '..', absolute paths, a computed name (anything but a string literal in the declared set), and a with-less open that is never closed, if your guard can't see the close. Each refusal gets a test. The declared inputs are the manifest's hashed files.
> D7 (no change to battery paths): test_golden_script_bytes and the existing battery tests stay byte-green. New EVENT_CALLS/CHANNEL_CALLS rows don't change any existing row's text (grep every old f-string form, GK A (51) 6).
> D8 (validation up front, GK A (61) 2): SystemCase refuses by name, naming case and field: an unknown kind, an unknown key, a bool as a number, NaN/inf, t_event ≤ 0, t_event ≥ t_end, an empty channel list, a duplicate channel name, and a channel kind that does not fit the element type (speed on a load).
> D9 (PR2 preview): one RAW per dispatch point, from the same apply_hour copy the campus RAW uses. system_cases and chain_fingerprint appear only when given (golden pins master's bytes). Any moved pin is recomputed by you on master and on the base (GK A (49) 2). The playback CSV's sha256 is in the manifest, and a read-back that checks it must not refuse packs master accepted.
> D10 (tests and mutants): your list plus: SBASE↔MBASE swapped, frequency 1+dev → dev, the PL sign, the clear time ±dt, the playback stops off by one sample, each D6 guard branch, and each D8 refusal. Run mutants.py on psse_system_cases.py and the touched part of psspy_scripts.py. List survivors and argue each against every entry point (GK A (63) 1, (59) 2). SAGC-1. One release-note fragment.

GK A (66) PR 2 plan GO with P1–P7, 2026-12-22, recorded verbatim:

> DC 47 PR 2 plan, GO with P1–P7. Record this GO verbatim under ## Comments in issue 47 (GK A (43)). Answers 1 and 2 are accepted as you wrote them: the whole dispatch point refuses on an open line or transformer switch or a closed bus-bus switch, with the series-capacitor bypass excepted; `off` gets its own wording; unsupplied buses refuse.
>
> Your question (the RAW's not-held values): yes, keep write_raw's text and list them. A blank RAW field is PSS/E's own default, not "not given", so the empty-cell rule (from #3038) doesn't carry over to the RAW. But split the list by what PSS/E does with each value:
>  - Solved by FNSL, listed as "starting value, solved": bus VM/VA, swing PG, and QG of a machine on a voltage-controlled bus (QT > QB).
>  - Fixed as an input: QG of any sgen or machine the RAW writes as PQ (QT = QB, or a type-1 bus). Its 0 is a dispatch assumption, the same defect as #3038 E4, and every case runs with no reactive support from it. List it as "assumed 0 Mvar: the dispatch point does not hold Q; the cases run without its reactive support". Put an assumed marker on each affected case row, and give the README a sentence on the effect.
>  Read write_raw to classify each element; don't guess. Test one PQ sgen and one PV machine.
>
> P1 (.dyr sharing): compare the record set (unit, bus, id, MBASE) independent of status, since status is the RAW's STAT. Your on/off test across two dispatch points must pass, and a changed MBASE or bus number must refuse by name. Test both.
> P2 (one hour helper): the block moved from campus_bundle.py:408 is called by both paths, and the existing bundle golden stays byte-identical. Pin it from master 7f170830, and recompute any pin you move on master and on the base (GK A (49) 2).
> P3 (RawIds from the RAW): the RAW-parse test compares every id set and STAT, plus `off` and BASKV, with RawIds on both dispatch points. The bus_fault base_kv check compares against BASKV with a stated tolerance (rel 1e-9), naming both values.
> P4 (fingerprint): chain_fingerprint must be exactly 64 lower-case hex, refused otherwise by name, and absent when not given, so master's manifest bytes hold (GK A (61) 4). A manifest with system_cases but no fingerprint is allowed.
> P5 (read-back): a pack written by master, and a pack written with neither new argument, pass byte-for-byte unchanged. Tampering with the playback, the dp RAW and the manifest each refuse by name. The new header key appears only when system_cases is present (GK A2 (11)).
> P6 (refusals): one test each, naming case and field (D8 style), including the collisions (a battery id, an existing file name, a raw named <case_id>.playback.csv), the load-plus-change below 0 MW, a channel on a machine with no .dyr record, duration_s below 0.001, and the script-side duration_s < DELT stop. Check the stop with the fake psspy at DELT and DELT − ε, like N2 in PR1.
> P7: mutants.py on psse_system_cases.py and every touched function (psse_pack, campus_bundle helper, raw_writer id helper, readback/pack), plus hand mutants on script text and constants. Survivors are argued against every entry point (GK A (63) 1, (59) 2). One release-note fragment. SAGC-1.

GK A (69) ruling on #3062, second-pass ask 1 (grid impedance), 2026-12-22, recorded verbatim:

> R1 (fix the grid in this PR). Every system script sets the grid machine's source impedance to the dispatch point's own minimum short-circuit case: Sk'' = `s_sc_min_mva`, X/R = 1 / `rx_min` (that case's own ratio, not the battery's X/R envelope), c = c_max, the battery's factor at its Sk-min corners. Reason: a weak grid is the harder case for the voltage and angle behaviour these events test before islanding, and it is what the battery's Sk-min corners use. It is not disclosed-only, because the scripts are new here and PR 3 would otherwise have to change every one.
> R2 (reuse, one formula). Build a `test_battery.Thevenin` and call `thevenin_impedances_ohm` at the nominal voltage of the grid's bus. Convert with Z·MBASE/kV², and write it with the battery's `macdat` MBASE check and `machine_chng_2` before `fnsl`. No second formula. Read the values from the dispatch point's network, not from the pack's.
> R3 (refusals). An in-service grid source whose `s_sc_min_mva` or `rx_min` is missing, not finite or not > 0 refuses by name, naming the dispatch point, before any file is written. If a dispatch point has more than one in-service grid source, set each or refuse by name. Never set the first only.
> R4 (what the pack says). Each case row and `system_cases.json` carry the grid basis: Sk'' in MVA, R/X, c, Z1 in pu and its MBASE. The README says in one sentence that the system cases run at the minimum Sk'' only, that the RAW's own 0.15 pu is replaced by the script, and that behaviour which is worse on a strong grid (grid-forming converter stability, fault current) is not covered. The bundle README no longer calls the grid "an infinite bus" without saying it sits behind that impedance; the text of a bundle without system cases keeps master's bytes.
> R5 (gensets: disclose here, fix before PR 3). A genset's RAW ZX stays 0.15 in this PR, with an "assumed" entry per in-service genset that names 0.15, its MBASE and the X''d of its .dyr record. PSS/E users' guidance is that the two must be equal, so a case with a genset can start wrong. File an issue to set ZX = X''d for every machine with a .dyr record, in the battery scripts too, since they read the same kind of RAW. PR 3 does not make a system case reachable until that issue is merged.
> R6 (tests). (a) A hand-computed literal of Z1 in pu, on a fixture where MBASE is not 100, Sk''min differs from Sk''max and rx_min differs from rx_max. (b) Two dispatch points with different Sk''min give different literals. (c) A fake-psspy run shows `machine_chng_2` on the grid machine before `fnsl` and `cong`, and the MBASE stop. (d) Mutants to kill: min to max, rx_min to rx_max, c_max to 1, MBASE dropped, the first dispatch point's values used for all, the grid id swapped with another machine.

GK A (69) conditions for PR 3, 2026-12-22, recorded verbatim:

> 1. The PR 3 plan names the grid corner of each event. Each SystemCase then has a required field for the corner, minimum or maximum, with no default: minimum = `s_sc_min_mva`, X/R = 1/`rx_min`, c_max; maximum = `s_sc_max_mva`, X/R = 1/`rx_max`, c_min, as the battery's corners. An event judged on fault current, or on a grid-forming converter while connected to the grid, also runs at the maximum corner. R3's refusal covers the pair the case uses. The case row names the corner, and the README says that the other corner is not covered unless a case for it is there. Tests: one hand literal per corner, and a killed mutant that pairs one corner's Sk with the other's X/R or c.
> 2. Issue 83 (a genset's ZX = X''d) is merged first, and cites a public source for the rule.

GK GridSpine (12) PR 3 plan GO with C1 to C10, 2026-12-22, recorded verbatim:

> GK GridSpine (12), DC 47 PR 3 PLAN: GO WITH CONDITIONS (grid and engine side; Security (15) answers for sections 1 to 4).
>
> Q1: (a), c_min at the maximum corner. Reason for the docstring: a time-domain run starts near 1.0 pu, not at c x Un. With c = 1.0 above 1 kV the source then gives the entered Sk''max current; c_max would give about 9 % less.
> Q2: (a) both corners for unit_trip, bess_trip, load_step, load_playback and bus_fault. NOT for islanding, see condition 1.
> Q3: (a) as proposed. Put the measured time and size of a pack at the caps in the PR body.
>
> Conditions
> 1. ISLANDING RUNS AT ONE CORNER (minimum), with the reason stated. Your reason for both is not right: the swing machine holds the voltage at its own bus in the power flow, so both corners start from the same campus state, and once the connection branch is open the grid's impedance is no longer in the island. The two traces would be the same. The README says: "the grid's strength does not affect this case". If a fault before the opening is ever added, that case runs at both.
> 2. IDLE GENSETS. `apply_hour` sets `in_service` from "built", so a genset at 0 MW is an in-service machine in the RAW and adds inertia, voltage support and short-circuit current to every case. At a dispatch point a genset that does not run in that hour has STAT 0. Use one rule for "runs": `frequency.cold_gensets`, as #3124 changes it. Test: two gensets, one idle; its STAT is 0, and a case that targets it is refused by name.
> 3. GENSETS OF SEVERAL UNITS. One machine stands for all units, so its MBASE and inertia are those of all, also when one unit runs, and unit_trip loses the whole genset. The .dyr is shared, so I do not ask for a change here, but `not_held` and the README name it per genset with a stated unit size, with the running and the built number of units. File an issue for modelling the running units.
> 4. SAME SOLVE. "The stored series is current" is not enough: the campus run can be older than the solve the series was made from. The series' solve must be the one of this campus run (`network_sha256` in its manifest); otherwise the case is not written and the reason is recorded. Test: project solved again, series renewed, campus run old.
> 5. HOUR WITHOUT A LOAD FLOW SOLUTION, or with units without supply: no dispatch point, refused by name with the run's own reason. It never becomes a RAW that only PSS/E finds to be unsolvable.
> 6. PLAYBACK AGAINST ITS LOAD. The case names the load the series belongs to and it must be the target load, in MW at the same bus. Samples are relative to the dispatch point's load: state and check how the difference is formed. The first sample's jump against the dispatch point is in the manifest, since it is a step of its own.
> 7. PACKS FROM #3062 without grid_corner or source: refuse by name, agreed. Never assume "minimum".
> 8. A CORNER THAT IS LEFT OUT stands in the case table as "not run" with its reason, not only in the README text.
> 9. Every existing checksum without cases stays; name any that moves.
> 10. Base on master after #3128 and #3124; if #3124 is late, open with your own test of condition 2 and send me the merge.
>
> The Expert event list with issue 28: no objection. Please record this in issue 47.

Security (15) PR 3 plan GO with S1 to S8, 2026-12-22, recorded verbatim:

> Security (15), DC 47 PR 3 plan: GO WITH CONDITIONS. This text may be recorded word for word in issue 47. I checked the plan against master 5e64adbe by reading; I ran nothing.
>
> S1 (who). As planned: only server code inside the campus job builds cases, in this PR and in issue 28. No route, chat tool, stored job setting or project file names a case, dispatch point, series, file or fingerprint. The job has more starters than the POST route: the chat tool campus_run_study and a requeue from the solve queue also start it. The test that an unknown setting never reaches the export covers all three, the stored settings of a requeued job included.
> S2 (caps). Your numbers are fine as a start. Check them before the first network copy and the first file, as planned. Put time and extra memory of one pack and of one run at the caps in the PR, on the largest shipped template. If a pack takes more than 60 s or 500 MB extra, lower the caps instead of accepting it. The job's stop request is asked at least between two packs.
> S3 (a refusal). A refused case, a cap or an unreadable series never fails the campus study: the reason stands in the status, and no half-written pack is listed or can be downloaded. Any error while a project file is read counts, not only ContractError and OSError. Test it through the campus job's own export step.
> S4 (series). Only the job's own project folder, as planned. A sensitivity case or a scenario child without a series of its own has none; it never reads its base's. Use the reader of #3108 (services/emt_playback.py) once its open ask is done, not a second one. Read each file's bytes once, compare the hash of those bytes and parse the same bytes; no pickle; no link that leaves the project; the size limit is checked before the file is read.
> S5 (generated scripts). Everything a script or its comments contain stays an id of the present patterns, a finite number or a fixed text. No name from a campus file or a project goes into a .py file. One test with a quote, a line break and three quotes in every name of the campus.
> S6 (read-back, items 5 to 7 and 9). As planned, and for manifest.json, system_cases.json and battery.json alike: bytes that are not UTF-8, a number too long for Python and a wrong type for any key the reader uses, "pack" as a list for example, are refused by name too. read_manifest catches only JSONDecodeError today. The writer's own refusal of a wrong chain_fingerprint (check_system_request) is cut as well.
> S7 (item 8). As planned, with the limit in the docstring. Files that an engineer uploaded as results are not listed in the manifest and must not trigger the refusal; test one.
> S8 (import). As planned: a test that a project bundle import drops psse/, dc_hires/ and smoothing/.
> The conditions of GK A in issue 82 stand, issue 83 first among them.
>
> Q1: (a), with S2.
> Q2: (a). No issue is needed now. If a route ever takes a pack from a user, or an import ever carries psse/, the server-side record of each manifest's SHA-256 comes first, in that same change.
>
> Please send me the head when it is pushed, with a line for each of S1 to S8 that names its test.

GK GridSpine (12) ruling on C1, an opening that forms no island, 2026-12-22, recorded verbatim:

> Condition C1: take (b). My reason for one corner was that the grid is gone after the opening. Where another path still reaches the grid, that reason is not there, and the case is an ordinary switching event, so the rule for the other events holds: both corners, or a "not run" row with its own reason.
> - Decide per dispatch point from the network of that point (open switches and branches included), with the function the export already has. If it cannot be decided, treat it as "still connected".
> - The case is not called an islanding in its note and README: "opening <branch> forms no island; the site stays connected through <other path>".
> - For a real islanding, the "not run" row gives the reason itself ("the grid is disconnected, so its strength does not affect this case"), not only "see its note". C8 is otherwise right as built.
> - Tests: two parallel connections, one opened: two corners, the traces' source data differ, no sentence about grid strength; the second one already open: a real islanding, one corner.

GK GridSpine (12) on C1, an opening that cuts off a part of the site, 2026-12-25 (PR #3448), recorded verbatim:

> - One corner with `ISLANDED` only when no load and no machine in service, other than the grid's own, stays on the grid's side of the opening, at that dispatch point.
> - Otherwise the rule for the other events holds: both corners, or a "not run" row with its own reason.
> - The note then names both sides, for example "opening (2, 3, '1') cuts off bus 3; bus 2 stays connected to the grid". The kind can stay "islanding", because an island does form.

PR 3 as built, 2026-12-22: `cs.psse_campus` takes the cases; the campus job passes none until issue 28 builds them.
