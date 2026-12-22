<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-21 (A): the reactive dispatch reports a fail that one capacitor step would cure

Status: needs-triage

**What is wrong.** For an hour outside the reactive band the engine puts the inverters at full output and then tries the capacitor steps one by one. It judges each step with the inverters still at full output, and keeps the count that is nearest to the band. The inverters back off only after that choice. A step that is right with the inverters backed off is therefore thrown away when it overshoots with them at full output.

**Numbers.** Campus with 25.2 MW at power factor 0.905, a battery inverter with 10 Mvar free, band +-2.0 Mvar, library bank 10 Mvar in one step (`harness/e8_reactive_purchase.py 10 10 2.0`, one 40 MVA transformer):

| | Bank | Reactive power at the connection | Verdict |
|---|---|---|---|
| Least-cost run | buys 1, then 2, then 3 banks, switches none on | 4.23 Mvar | fail, "no further candidate in the library" |
| Joint optimisation, same campus and library | 1 bank, on; inverters at 5.7 Mvar | -1.60 Mvar | pass |

Second route, on a network built by hand (`harness/e8_reactive_dispatch.py`): 120 random hours, 4 where the engine misses a setting that is in the band, none where it passes one that is not. Example: 25.2 MW, 8.7 Mvar free, 8.4 Mvar step, band +-2.0: the engine leaves the bank off and stops at 4.47 Mvar; with the bank on the battery can hold anything from -4.93 to 4.02 Mvar.

**Effect.** A compliant campus reads "fail" at the connection point, and the least-cost run prices banks that do not help.

**Line at fault.** `gridspine/static/campus_reactive.py` `reactive_need`: `outside(_pcc_q(net))` inside the step loop, and the `d > best_d` stop. The module text describes the same rule.

**Fix.** Judge each step count by the range the continuous sources can reach (full output to zero), not by full output alone. Test: the campus above, 1 bank on, in the band.
