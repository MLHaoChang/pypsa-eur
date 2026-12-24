<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-12 — An outage rate without a repair time is run at one hour, and only the log says so

Status: ready-for-agent
Rank: B
Area: E4

Paths are under `pypsa-gui/backend/services/adequacy/`.

**What is wrong.** When a unit has a typed outage rate, no repair time, and a carrier without a library value, the Monte Carlo repairs it in 1 h. One-hour outages fit inside a battery; real ones do not.

**Reproduction.** `repro/e4/e4_12_repair_time_and_two_areas.py`: 3 x 10 MW, 5 %, 20 MW load, 12 MW / 48 MWh battery.

| Repair time | LOLE | EUE |
|---|---|---|
| Blank | **1.1 h** | 9 MWh |
| 1 h | 1.1 h | 9 MWh |
| 50 h (the library's value for gas) | 56.3 h | 559 MWh |

Neither the result's notes nor its assumption rows name it; the reliability diagram and the feeder rows refuse the same gap.

A typed repair time below 1 h is also raised to 1 h in the diagram's MTBF, repair time and events: 0.5 h at 0.1 % shows MTBF 999 h for 499.5 h. The availability stays right (D).

**Line at fault.** `mc.py:680` `transition_probs`; `run_assumptions.py` `_outage_rows`.

**Fix.** Refuse the run naming the units, as the diagram does, or take a stated default repair time with an assumption row that opens the field. For the diagram, use the typed repair time: only the Monte Carlo needs the hour.

**Test.** Blank repair time never gives a figure without a row that names it.

**2026-12-24, review of the branch.** A unit that would fail more than once a step keeps at least the share of time out
that was entered. A member that never fails no longer pulls the repair time of a shared event towards one hour. The
out-of-date rules also read a Link's common outage, and a Link the study leaves out needs no repair time for it. A
firm backup Link without a repair time stays "not credited, 0 MW" with its note: that errs on the safe side.
