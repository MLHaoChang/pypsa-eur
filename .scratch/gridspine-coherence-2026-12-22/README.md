<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GridSpine coherence review, 2026-12-22

Master f11b1555. Five read-only traces followed assets through the software: planning into grid studies (A), the campus electrical chain (B), reliability and money (C), imports and exports (D), out-of-date marking (E).

## Owner summary

**The engines mostly work; the joins between them do not always hold.** Inside one run, the campus engines read the same plant, cost totals match the solve, and power flow survives a PSS/E or PowerFactory round trip. The faults are at the hand-offs, and most of them are silent.

1. **Old results travel forward as if they were current (01, 02, 03, 08, 09, 16).** After an edit, a failed solve or a re-solve, later studies can run on old power flows, ratings or settings and still read "current". The compliance pack, a submission document, can print such a study.
2. **Staged projects show two wrong headline figures (04, 05).** Cost per MWh in the energy-hub study is about 7 times too high on the staged data-centre template. Critical-load availability counts retired and future units.
3. **Some assets disappear without a message (10, 12, 15).** The planning study drops batteries and process links. The campus model drops transformers that came from an import.
4. **Exported PSS/E and PowerFactory cases differ from the study (06, 07, 14)** in reactive power, source impedance and machine data.
5. **The chain runs one way.** The planning study runs only on the built-in 39-bus grid, and nothing it finds returns to the expansion plan. Campus reinforcement returns as cost, but later checks still use the old transformers (17). The chain feedback work (DC 32, then DC 29) covers the data-centre study only.

**Until 01, 02 and 03 are fixed:** after any change, re-solve and save, redraft the campus, and re-run the studies before exporting. A redraft can replace edits made by hand in the campus file.

### Owner answers, 2026-12-22

Relayed by the coordinator.

| # | Question | Answer |
|---|---|---|
| Q1 | Which period does critical-load availability stand for on a staged project? | The worst period, with every period listed (STAGED-OUTAGE-1; issue 04). |
| Q2 | Correct the cost per MWh on staged projects? | Yes, now (FIX-FIRST-1; issue 05). "Build · Study cost and LCOE" builds it. |
| Q3 | Should the planning study accept a real project's grid? | Yes, in slices: first projects with full line and transformer data, the rest refused by name (REAL-GRID-DYN-1; issue 23). |
| Q4 | Should grid findings return to the expansion plan outside the data-centre chain? | Yes, after DC 32 and DC 29, reusing their constraint format (GRID-FEEDBACK-1; issue 24). |

## Ranked gaps

Ranked by user impact. "Ready" issues can be built; "needs-triage" ones wait for a plan or for someone to take them. 23, 24 and 30 are new capability, so their place is not a ranking. 25 was added while 13 was built.

| # | Gap | Size | Status |
|---|---|---|---|
| 01 | [A kept or failed solve feeds the planning and campus studies, which then read current](issues/01-old-or-failed-solve-feeds-later-studies.md) | M | ready-for-agent |
| 02 | [After a re-solve the campus study keeps the old ratings and reads fresh](issues/02-campus-keeps-old-ratings-after-a-re-solve.md) | M | ready-for-agent |
| 03 | [Island settings edited after the draft never reach frequency or short circuit](issues/03-island-settings-do-not-reach-the-campus-run.md) | M | ready-for-agent |
| 04 | [Critical-load availability counts retired and future units](issues/04-critical-load-availability-ignores-periods.md) | M | ready-for-agent |
| 05 | [The study's cost per MWh is about 7 times too high on staged projects](issues/05-staged-study-lcoe-omits-period-years.md) | S | ready-for-agent |
| 06 | [PSS/E and PowerFactory hour cases lose the study's reactive dispatch](issues/06-exported-hour-loses-the-reactive-dispatch.md) | M | ready-for-agent |
| 07 | [The PowerFactory export drops machine and earthing data without saying so](issues/07-powerfactory-export-loses-machine-and-earthing-data.md) | M | ready-for-agent |
| 08 | [A reliability study still reads current after a re-solve changes the capacities](issues/08-reliability-study-survives-a-re-solve.md) | M | ready-for-agent |
| 09 | [The grid-compliance pack prints an out-of-date study without saying so](issues/09-compliance-pack-prints-out-of-date-tables.md) | S | done |
| 10 | [The planning study drops batteries and process links, and never checks the balance](issues/10-planning-study-drops-batteries-and-process-links.md) | S | ready-for-agent |
| 11 | [AC power flow ignores the chosen slack bus and uses the unexpanded transformer](issues/11-ac-power-flow-ignores-the-chosen-slack-bus.md) | S | ready-for-agent |
| 12 | [The campus draft drops or revives elements without listing them](issues/12-campus-draft-drops-elements-silently.md) | M | ready-for-agent |
| 13 | [A 60 Hz import becomes a 50 Hz campus](issues/13-a-60-hz-import-becomes-a-50-hz-campus.md) | S | ready-for-agent |
| 14 | [The PSS/E file has fixed source impedances and rounds short lines badly](issues/14-raw-source-impedance-and-short-lines.md) | S | ready-for-agent |
| 15 | [The link-outage sweep skips links the solver sized](issues/15-link-outage-sweep-skips-solver-sized-links.md) | S | ready-for-agent |
| 16 | [Four panels do not say that the flow behind them is out of date](issues/16-out-of-date-flow-not-shown-by-four-readers.md) | S | done |
| 17 | [Later checks and exports use the campus from before reinforcement](issues/17-later-checks-use-the-campus-before-reinforcement.md) | S (label) / L (rerun) | needs-triage |
| 18 | [A genset fleet is several units in one check and one machine in the others](issues/18-genset-fleet-counted-differently.md) | M | needs-triage |
| 19 | [The stated rated power factor does not set the campus MVA](issues/19-rated-power-factor-ignored-by-the-campus.md) | S | ready-for-agent |
| 20 | [The planning study ignores what the expansion built](issues/20-planning-study-ignores-expansion-results.md) | S (refuse) / L (carry) | needs-triage |
| 21 | [Small import and adequacy gaps](issues/21-small-import-and-adequacy-gaps.md) | S each | ready-for-agent |
| 22 | [Island checks take minutes for a day and do not finish for a week](issues/22-island-checks-do-not-scale-to-a-week.md) | M | needs-triage |
| 23 | [The planning study accepts a real project's grid](issues/23-planning-study-accepts-a-real-grid.md) | L | needs-triage |
| 24 | [Grid findings return to the expansion plan](issues/24-grid-findings-return-to-the-expansion-plan.md) | L | needs-triage |
| 25 | [An island solve before the first draft uses 50 Hz on a 60 Hz import](issues/25-island-solve-before-the-first-draft-uses-50-hz.md) | S | needs-triage |
| 30 | [The planning study carries batteries and process links](issues/30-planning-study-carries-batteries-and-links.md) | L | needs-triage |
| 31 | [A solver-settings edit leaves the results without an out-of-date label](issues/31-solver-settings-edit-leaves-results-unlabelled.md) | M | needs-triage |
| 37 | [The Guided grid-checks tile cuts off "not checked"](issues/37-guided-grid-tile-cuts-off-its-count.md) | S | done |

**Build order.** 01 first, since 08 and part of 16 depend on it. Then 02 with 03, 10 with 11, 09, 12 with 19, 13 and 15. 06, 07 and 14 wait for open PRs #3038 and #3039, which change the same packs. 04 is ready; its callers in DC 27 and DC 32 need coordinating. 05 is with another session.

**Overlap with the Expert audit of the same day** (`.scratch/walkthroughs/e2e-2026-12-22/dc-expert/`, on its own branch when this was written). Its issues 10, 34 and 35 are the same faults as 04, part of 14 and part of 07, and 14, 15 and 36 are the same family as 01, 09 and 16. Each is built once. That session is fixing its 02, 07 and 08, so they are not filed here.

## Engine map

| Engine or stage | Reads | Gives | Stored | Units, base | Read by |
|---|---|---|---|---|---|
| Expansion, commitment, dispatch (`services/solver/`) | network, solver settings, sidecars | dispatch, solved sizes, prices | `network.nc`, solver state | MW, MWh; hours × period years | everything below |
| Contingency dispatch (`solver/contingency_dispatch.py`) | network, loss scenarios | dispatch per loss | network meta | MW, MWh/yr | Results |
| AC power flow (`ac_pf_service.py`) | live solved network | voltages, flows, convergence | solver state | MW, Mvar, pu | Results, run gates |
| Planning to dynamics (`gridspine/drivers/year_study.py`) | generator and load tables, built-in 39-bus grid | load flow, N-1, short circuit, strength, capacity | `gridspine/run` | 60 Hz, machine MVA from templates | study panel, workbook, chat |
| Adequacy (`adequacy/copt.py`, `mc.py`, `elcc.py`) | solved sizes, outage data, activity | LOLE, EENS per period | study result | h, MWh per year | hub study, sizing loop |
| Reliability diagram, RAM, FMECA (`adequacy/rbd.py`, `ram.py`, `fmeca.py`) | network tables, outage data | availability, single points of failure | stage record, study result | h/yr | mix verdict, contingency dispatch, chain feedback |
| Sizing loop (`adequacy/sizing_loop.py`) | single-period network, cuts | cuts, rounds, sizes | loop record | MW, MWh | solve |
| Campus draft (`gridspine/producers/campus.py`) | solved network, island settings | campus file, hourly tables | `campus_electrical/` | MW, MVA, kV; typical values marked assumed | every campus engine |
| Campus load flow and sizing (`static/campus_flow.py`, `campus_reactive.py`) | campus, chosen hours | sizing, voltages, reactive setpoints | run folder | MVA, pu | schedule, investment, readiness |
| Short circuit (`static/campus_sc.py`, `island_sc.py`) | campus, units per period | fault levels | run folder | kA, IEC 60909 | ratings, SSTI, readiness |
| Islanding, frequency (`solver/island.py`, `static/frequency.py`) | network, island settings, campus blocks | island hours, nadir, RoCoF | run folder | H on unit MVA, droop on rated MW | cuts, EMT workbook, readiness |
| Control and tuning (`services/control_strategy.py`, `static/gfm_tuning.py`) | campus | proposals | campus file and island settings, on apply | pu on unit MVA | user |
| Torsional, SSTI (`static/ssti_uif.py`, `subsync_scan.py`) | campus, fault levels | interaction factor, bands | run folder | MVA, Hz | readiness, compliance pack, smoothing |
| Power quality (`static/harmonics.py`, `flicker.py`) | process links, grid fault level | THD, Pst | run folder | %, MVA | readiness |
| Grid-code compliance (`services/grid_compliance/`) | campus run, judgments | tracker, pack | project folder | per grid code | submission |
| Campus investment (`static/campus_invest.py`, `campus_milp.py`) | campus, library | purchases, cost, invested campus | run folder | EUR, EUR/a | investment case |
| Finance (`services/finance/`, `business_case/`) | solved sizes, ledger, campus cost | NPV, IRR | project meta | EUR per year | report |
| Import (`gridspine/ingest/`) | RAW, DYR, CON, DGS, PLEXOS, Excel | network, sidecars, report | new project | ohm, MVA | every path |
| Export (`gridspine/handoff/`) | campus at an hour | RAW, SEQ, DYR, DGS, EMT packs | run folder | RAW on 100 MVA; DYR on machine MVA | outside tools |
| Read-back (`gridspine/readback/`) | outside results, pack | judgments | bundle | pu, MW | panel, chat, compliance pack |

## Hand-offs

"Confirmed" means a script in `repro/` showed it. "Read" means code reading only.

| From | To | What passes | What breaks | Evidence |
|---|---|---|---|---|
| Solve, edited or failed | planning study, campus study | saved dispatch | accepted and read as current (01) | Confirmed E e1, e5b |
| Re-solve | campus file | dispatch | ratings and new units stay old (02) | Confirmed B b1 |
| Island settings | campus file | only at the draft | later edits lost (03) | Confirmed B b2, E e4 |
| Re-solve | reliability study | solved sizes | old result still reads current (08) | Confirmed E e2 |
| Solve | timeline, cooling plant, SCUC panel | dispatch | not marked out of date (16) | Confirmed E e3, e7 |
| Solve | planning study | generators, loads | batteries, links, reinforcement and period dropped (10, 20) | Confirmed A a2, a7 |
| Solve | AC power flow | dispatch, sizes | slack choice and grown transformer impedance ignored (11) | Confirmed A a1 |
| Network | campus draft | links, lines, units, loads | transformers, shunts, stores and `active` ignored (12) | Confirmed A a3, B b3, D t12 |
| Island settings | campus MVA | unit data | stated power factor ignored (19) | Confirmed B b2 |
| Campus fleet row | frequency, restart, SSTI, schedule | MW and unit size | counted differently (18) | Confirmed B b5, b6 |
| Staged fleet | reliability diagram | sizes, peak | no periods (04) | Confirmed C s10 |
| Cost | study cost per MWh | cost, energy | energy lacks period years (05) | Confirmed C s3 |
| Solved links | outage sweep | stated size | solver-sized links skipped (15) | Confirmed C s5 |
| Campus investment | later checks, packs | nothing | old transformers used (17) | Confirmed B b4 (short circuit); others Read |
| Campus investment | equipment schedule | nothing | disagrees with the purchase (audit 07) | Confirmed B b4 |
| Campus study | compliance pack | tables | out-of-date study not marked (09) | Confirmed E e6 (GC-08); GC-07 Read |
| Grid-code change | investment case | campus equipment | not flagged; no wrong cost shown (16) | Confirmed E e4 |
| Campus hour | RAW, DGS | active power | reactive dispatch lost (06) | Confirmed D t9, t11 |
| Campus machines | RAW, DGS | MVA, impedances | fixed source impedance, no machine data (07, 14) | Confirmed D t9, t4 |
| Import | campus draft | network | frequency lost, transformers dropped (12, 13) | Confirmed D t2, t12 |
| Import | dynamics export | sidecars | nothing reads them (21) | Read |
| Planning study | expansion | nothing | no return path (24) | Read |

**Checked and holding.** Capacity per period in the Monte Carlo. Horizon cost against the objective. Finance inputs against the solve, for one built stage. Periods and weightings into the campus (read only). Typed and parallel lines. PSS/E and PowerFactory round trips of taps, phase shifts, parallel circuits and out-of-service lines and loads. The Excel workbook apart from frequency. Refusals that are loud: a multi-period sizing loop, a battery built as Store plus Links in the campus, a real grid in the planning study.

## Not covered

- No PSS/E, PowerFactory or PSCAD run; files were read back with the repo's readers or pandapower.
- PLEXOS round trips, `ingest/aggregate.py`, commercial terms, the decision study and most report builders.
- ELCC, coupling, frontier, maintenance, stress and myopic runs were searched, not traced. Torsional inputs, load smoothing, campus MILP, unbalance and voltage control were not opened in depth.
- Undo and changes of period or hour were not scripted. Scale was timed only for island checks and for file import and export.

## Re-running the evidence

The scripts in `repro/` print; they assert little, and some paths assume the repo at `/home/user/pypsa-eur`. A, C and D: from the script's folder, `PYTHONPATH=.:/home/user/pypsa-eur/pypsa-gui/backend:/home/user/pypsa-eur /root/.venv-pypsa-gui/bin/python <script>`; run C's `s3` before `s4` and `s7`, and `s8` before `s9` and `s10`. B: `bash run.sh test_b1.py`. E: `bash run.sh test_e1.py`. They write `.nc` and `.out` files next to themselves; do not commit those. The review re-ran a1, a2, b1, b2, e1, e2, e6, s3, s5, s10, t4, t9 and t11 and got the traces' figures. The other figures come from the traces' own runs.
