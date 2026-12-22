<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E3 — Control design and dynamics

State: partly checked, on master 5e64adbe. "Not checked" lists the rest. Findings: `issues/e3-*.md`; evidence: `harness/e3_findings.py`; lasting tests: `tests/gridspine/test_engine_check_e3.py`.

## Inventory

"Right" and "wrong" mean recomputed by something other than the engine. "Read" means the code looked right, which is not a check.

| Figure | Unit | Formula | Where | Recomputed with | Result |
|---|---|---|---|---|---|
| Rate of change at 0 | Hz/s | f0 x step / (2 H S) | `static/frequency.py` `simulate` | existing closed-form test | read |
| Lowest frequency and its time | Hz, s | swing equation, governor lag, battery droop and limit | same | scipy, 9 cases, 4 with the battery at its limit | right to 1e-4 Hz |
| Settled frequency, linear and at a limit | Hz | step / sum of droop gains | same | scipy; by hand | right, unless the run ends too early: **E3-04** |
| Fast-response battery (deadband, delay, ramp) | MW | | `_fw_step` | separate integration | right (0.002 Hz) |
| Rate of change over 500 ms | Hz/s | f(0.5 s) / 0.5 s | `metrics` | moving window, two traces | **wrong, E3-01** |
| Battery power in an event | MW | rated power | `units_from_campus` | separate integration | **wrong when empty, E3-02** |
| UPS relief and bridge | MW, s | IT load; energy / IT load | `e4_ups_bridged`, `_ups_step` | by hand | **rating ignored, E3-03** |
| Inertia, droop gain and rate-of-change rows in the solve | MW s, MW/Hz | 2M >= f0 x step / limit | `solver/island.py` `_instant_rows`, `_seamless_rows` | | read; same formulas as the check |
| Recommended droop and inertia | %, s | search by halving | `static/gfm_tuning.py` | 140 random one-genset, one-battery cases | right: none of the 49 "not achievable" answers had a passing point on a 63-point grid. 4 other cases: the setting passes with its 10 % margin when judged separately |
| Plant voltage, P and Q under Q(V), power factor and voltage control | pu, MW, Mvar | grid behind its impedance | `static/voltage_control.py` `control_case` | separate two-bus solution, 18 cases, 5 at a limit | right to 1e-5 pu, 0.001 Mvar |
| Reactive range at the connection point | Mvar | | `poc_pq_chart` | | read |
| Order of the .dyr fields: GENROU, GENSAL, DEGOV1, SEXS, GGOV1, ESST4B, IEEEST, TGOV1, REPCA1 | | | `handoff/dyr_writer.py` | the checker's knowledge of the models | read; not compared with the PSS/E manual |
| DEGOV1 values | | typical set | `handoff/campus_bundle.py` | eigenvalues; time simulation | **unstable, E3-05**; **droop base, E3-06** |
| Battery droop, limits, inertia by name | pu | x S / P | `_gfm_rows` | by hand | right |
| EMT fault impedance | ohm | v / (1 - v) x Z; one phase with 2 Z1 + Z0 | `handoff/test_battery.py` | by hand | right |
| EMT converter table | | campus values unchanged | `handoff/converter_controls.py` | | read |
| Pass and fail on a result file | | | `readback/judge.py`, `pack.py` | constructed files, whole and cut | **wrong on short files, E3-07**; the rest read |

## Not checked

- Load-shedding stages: the frequency engine has none.
- UPS-bridged block pickup and planned islanding against a separate simulation; 60 Hz cases; cut sizes (E8).
- `campus_milp.py`: it chooses electrical equipment, not unit schedules. Its own tests hold a brute-force case; not repeated here.
- `control_strategy.py` rules, load tap changers, two controllers acting on each other.
- REGCA1, REECA1, REECC1 and type 3 wind field order and values; any run in PSS/E, PSCAD or PowerFactory.
- `emt_network.py`, the EMT workbook, and the read-back of system events.
- The full table of input sources and whether each is shown to the user.
- Any whole project from solve to report. The figures here come from small cases.

## Notes (D)

- E3 trips the unit with the largest output. An idle battery that alone forms the island is not the one tripped, though its loss is worse. Found by reading; the choice should be stated.
- A reactive-current test passes on the first sample that reaches the target; later samples are not read. Found by reading; the module says "reaches".
