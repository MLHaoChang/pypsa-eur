# E2E audit: grid studies and model exchange - 2026-12-22

Status of this audit: **in progress, handed over**. Real app on master `f11b1555` (API :8000, Vite :5173, system Python), dev admin. No PSS/E or PowerFactory here: every export was checked by parsing and by our own solvers, never in the target tool.

The scripts named here and in the issues as `repro/...` are not kept in the tree. They are in this branch's history: `git show 1edea544cbff8299cf2f744901ff6dd27eeb901e:.scratch/walkthroughs/e2e-2026-12-22/grid/repro/<path>`.

## Walked, with evidence

| stage | how | figure shown | independent figure | result |
|---|---|---|---|---|
| Planning study, IEEE 39-bus, 48 h, k 4 | API; result panel read in the browser (Expert) | 11 hours, all stages done | - | pass |
| Power flow, hour 19 | bundle RAW through my own Ybus Newton solver (`repro/walk/rawpf.py`) | lf_bus.csv | max 2.3e-7 pu, 3.5e-5 deg | pass |
| Short circuit max, hour 19 | IEC 60909 by hand from Ybus (`sc.py`, taps ignored) | fault_levels.csv | median 0.03 %, worst 1.0 % at BUS_31 | pass |
| Connection capacity | browser and API, BUS_16 load, hour 2 | 5.6 MW AC, same binding element | API 5.625 MW | pass (display); the AC search itself was not checked independently |
| Connection assessment | browser and API, 200 MW at BUS_16 | same rows and values as the API | - | pass (display) |
| PowerFactory read-back | API; browser upload only with a refused file | exact copy 39/39; a missing bus is refused by name | - | fail on imperfect files (issue 04) |
| Campus grid study, data centre template | API only | completed, 29 result sections, not stale | - | ran; the results were not checked |
| Run + AC stage on imported case14 | API | optimal, then ac_pf_ok; app voltages not read | - | ran; not compared |

Known independent result: imported case14 losses are 13.393 MW, the textbook value.

## Round trips

| case | path | counts and statuses | power flow against my solver |
|---|---|---|---|
| case14 | RAW, import | 14/17/3 kept, switched shunt kept | 4e-16 pu |
| tricky (open line and transformer, parallels, taps, 5 deg shift, dead shunt, dead generator) | RAW, import | all kept with their status | 5e-10 pu once the dead shunt is removed; 0.34 pu with it (issue 02) |
| case14, tricky | import, then NetCDF, CSV or Excel out and in | kept | same as the import |
| case14, tricky | import, then MATPOWER out and in | transformers 3 to 0 and 4 to 0, dead parts live, shunts lost | 0.27 pu off; tricky does not solve (issue 03) |
| case39 hour 19 | study bundle RAW, import | 39/35/11, 15 machines | 0.0079 pu at BUS_37 (issue 02); p_nom short of load (issue 07) |
| data centre campus, hour 0 | campus RAW v33, import | 3 buses, 2 transformers, 8 machines | equal to 6 decimals |
| same | campus DGS, import | same parts | 2e-5 pu and 0.007 deg from the RAW; cause not looked into |

The subagent's engine-level table (taps, off-nominal windings, 60 Hz, scaling: RAW within 5e-5 pu, DGS below 1e-9) comes from `repro/exports`. The app has no RAW or DGS export for an imported project, so import, study, export, re-import of the same model is only possible through Excel, NetCDF, CSV and MATPOWER.

## Findings

| id | what is wrong | severity | action |
|---|---|---|---|
| 01 | A switched-off line or transformer in a loop makes Run infeasible, or optimal with wrong flows | major | fixed |
| 02 | AC power flow counts switched-off shunts and lets a switched-off generator hold its bus voltage | major | fixed |
| 03 | MATPOWER export leaves out every transformer; import ignores status, taps and shunts | major | #3162 |
| 04 | An imperfect PowerFactory CSV gives a 500 instead of a refusal | minor | filed |
| 05 | A truncated EMT or PSS/E recording is judged as a complete one | major | filed |
| 06 | Hours and N-1 cases whose load flow has no solution are dropped, so checks read PASS | major | filed |
| 07 | RAW generators carry PT = MBASE and PB = 0, so the study's own case cannot serve its load once imported | major | filed |
| 08 | RAW ZSORCE is 0 + j0.15 for every machine | major | filed |
| 09 | A STATCOM is exported as a machine regulating 1.0 pu | minor | filed |
| 10 | Short ties at 220 kV and above are written with R = X = 0.00000 | minor | filed |
| 11 | The .seq grid impedance has no voltage factor c | minor | filed |
| 12 | The chosen harmonic filter is in the v33 RAW but not in the v35 RAW | minor | filed |
| 13 | The DGS drops earthing transformers and ignores open line and transformer switches without a note | minor | filed |
| 14 | PSS/E v35/v36 files with @! header lines are refused | major | filed |
| 15 | DGS import ignores ngnum, constant-Q machines, out-of-service terminals and couplers, and rating factors | major | filed |
| 16 | PSS/E v35+ distributed generation on a load is dropped silently | minor | filed |
| 17 | The Excel input workbook imports assets on a missing node or with an unknown type without a word | minor | filed |
| 18 | A rerun of the planning study keeps the earlier run's bundles, read-back, capacity and assessments | major | filed |
| 19 | A synchronous machine's template edit reaches the fault level and the ledger but not the ranking or the .dyr | major | filed |
| 20 | One selected hour that does not solve fails the whole screened study | minor | filed |
| 21 | Planning panel: stale ledger, Resume re-solves, packet names the next source | polish | filed |
| 22 | The grid-check count stays ready after the grid code changes | minor | filed |
| 23 | The AC power flow's slack bus setting has no effect | major | filed |
| 24 | gridspine run without the app keeps PyPSA's switched-off branches | minor | filed |

Issues marked "subagent" in their Evidence were reproduced by a review subagent's script, not re-run by the walking session.

## Not reached

- The assistant, at every stage: no turn, live or scripted. The key rule is KEY-1.
- Guided mode, and Expert Grid study and results in the browser; charts and maps against their data.
- The 16 findings of 2026-12-09: Status lines not rechecked. Seen in passing over the API: 08 (suggested name is the file comment) and 09 (assumed list repeats per line) are still there.
- Import dialog in the browser; DGS `.xlsx`; DYR and CON values; PLEXOS.
- Reactive capability, voltage control, harmonics and TRGC figures; EMT upload and judge through the app; EMT sheets (open PRs #3038, #3039).
- Fault levels, minimum case; N-1 rows (a subagent matched 60 random rows to pandapower).
- A multi-period network with a switched-off branch.

Issues 04-06, 23 and 24 are in the files of PR #3061.
