<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-03 — With 3-hour steps the Monte Carlo gives a battery three times its energy

Status: done (#3111); merged 2026-12-23, checked against master 2026-12-30
Rank: A
Area: E4, Monte Carlo

**What is wrong.** The Monte Carlo treats every time step as one hour. The project's time axis can have 3-hour or 15-minute steps, and then storage energy and repair times are read on the wrong clock.

**Reproduction.** `.scratch/engine-check-2026-12-22/repro/e4/e4_01_to_04.py`, part 3. Constant 10 MW load, no sun for 12 h, 10 MW / 40 MWh battery. By hand the battery lasts 4 h, so 8 h and 80 MWh are lost.

| Step | Engine LOLE, EENS | LP on the same network |
|---|---|---|
| 1 h | 8 h, 80 MWh | 80 MWh |
| 3 h | **0 h, 0 MWh** | 80 MWh |

At 15 minutes the battery is drained four times too fast, so the error reads as less reliable. The repair time is misread too: 50 h becomes 50 steps, which is 150 h at a 3-hour step. That leaves the average availability right but changes how long an outage outlasts a battery.

**Who sees it.** Every Monte Carlo reader (certification, panel, capacity credit, loops) on a project with a step other than 1 h. The snapshot page offers "3h". No message in preflight or in the result. The solve itself is right: it uses the snapshot weights for the stored energy.

**Line at fault.** `services/adequacy/mc.py` `_dispatch` (energy = MW x 1 h) and `transition_probs` / `_unit_chain` (hazard per step = per hour). The module text says "weights scale accounting, not dynamics", which is right for a representative week of weight 52 and wrong for a step length.

**Fix.** Read the step from the snapshot index (`services/snapshot_index.hours_per_step`), not from the weights, carry it in `MCInputs`, and use it in the dispatch and the hazards. Until then refuse a storage or outage study when the step is not 1 h, naming the step. `event_h` and `resolution_floor_h` read the weights and stay as they are.

**Test.** The table above at 15 min, 1 h and 3 h: same LOLE and EENS; a two-unit fleet whose outage lengths average the repair time in hours at each step.
