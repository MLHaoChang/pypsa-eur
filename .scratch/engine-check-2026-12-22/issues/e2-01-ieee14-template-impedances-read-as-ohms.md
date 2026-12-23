<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-01 The IEEE 14-bus template loses 0.03 MW where the case loses 6.8 MW

Status: fix in #3160 (open)
Rank: A
Size: S

**What.** The template writes the case's per-unit branch impedances (100 MVA, 132 kV) into PyPSA's `Line.r` and `Line.x`, which are in ohm. Every impedance is 174.24 times too small (132² / 100).

| First hour, load 160.6 MW | Engine | Right | Source |
|---|---|---|---|
| Losses | 0.035 MW | 6.781 MW | own Newton solver on the case's per-unit values; the engine gives 6.781 too once r and x are in ohm |
| Lowest voltage | 0.9997 pu | 0.938 pu | same |
| Largest angle | 0.07° | 12.2° | same |

The dispatch and the active flows of the optimisation are right: they depend only on the ratios between the reactances. Losses in the optimisation (`transmission_losses`), the AC power flow, voltages and angles are wrong.

**Also, and not said to the user:** the template has no reactive load, no line charging, no shunt at bus 9 and no transformer taps. The published solution (losses 13.39 MW at 259 MW) can therefore not be reached with it. `3bus` states x = 0.1 and r = 0.01 at 220 kV, also far below any real line (its loads are invented, so there is no right value to compare with).

**Who sees it.** Anyone who starts from "IEEE 14-Bus" and opens Load Flow, Losses or Voltages.

**Line.** `pypsa-gui/backend/project_templates/_build.py:204-223` (the comment says "in p.u. on 100 MVA base"); 3bus at `:148`.

**Reproduce.** `build_ieee14()`, `optimize()`, `run_ac_pf_stage()`; compare `p0 + p1` summed over the lines before and after `n.lines[["r","x"]] *= 132**2/100`.

**Fix.** Multiply r and x by `v_nom² / 100`. Add the case's Q loads, charging, bus 9 shunt and three transformers with their taps, or say on the template card that it is a dispatch example without them. Existing projects made from the template keep the old values: name them on open.

**Test.** The template's hour scaled to 259 MW with the case's dispatch against the published bus table (the reference is already in `test_engine_check_e2_ac_pf.py`).
