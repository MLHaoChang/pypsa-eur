# 02 A campus load cannot have a leading power factor

Status: needs-triage

The campus file takes a load's power factor in (0, 1], always lagging. A load whose project states a leading demand (negative `q_set`) is drafted at 1.0. In reality it raises the voltage and pushes Mvar into the grid. PR 2 makes this visible: the draft names the load, and a pass of `pcc_reactive`, `pcc_q_band`, `pcc_power_factor` and `campus_voltage` reads "not judged" while the demand is left out.

**Wanted.** The campus file accepts a leading load, and the study solves with it. The four checks are then judged again.

**Test.** A load of 4 MW with -3 Mvar against a direct load flow: same voltages and exchange.

Asked for by GK GridSpine (12), 22 December 2026.
