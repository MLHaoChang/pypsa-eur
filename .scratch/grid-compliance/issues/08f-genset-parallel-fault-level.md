<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-08f Two gensets of different x''d on one bus: fault level above the sum

Status: done (#2321)
Model: claude-opus-5-5
Review: GK A
Blocked by: none
Size: M
Type: bug
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A2, gridspine)
Owner decision: GC-SCOPE-1, GC-TEXT-1
Likely files: `gridspine/static/island_sc.py`, `gridspine/static/campus_sc.py`, `tests/gridspine/test_island_sc.py`

**Confidentiality (GC-TEXT-1).** Cite only the public grid code (SAGC / TRGC by SE / NGSA) and generic engineering.

## Why

Found while building GC-08b. Islanded (`machine_net(..., island=True)`), two gensets on the same 20 kV bus
with the same R/X but different x''d give a combined Ik'' above the sum of each alone, which parallel
passive impedances cannot do: with S_r 12.5 / 8 MVA and x''d 0.15 / 0.2 (R/X 0.07), S''k is 90.61 and
44.69 MVA alone but 137.80 MVA together (sum 135.30, +1.8%); 0.15 / 0.25 gives about +4%. With equal x''d
they add exactly. pandapower prints its "faults near generators" warning. The excess raises SC_tot and,
in the SSTI screen, overstates UIF (the safe side), but it also overstates switchgear duty in `campus_sc`.

## What to build

Diagnose (`diagnosing-bugs`): whether `machine_net` builds the gensets wrongly (K_G, rdss, cos phi) or
pandapower's near-generator handling merges same-bus generators; fix or record the reason.

## Done when

- A test pins two gensets of different x''d on one bus against the hand IEC 60909 sum of admittances, or
  documents why IEC 60909 gives otherwise.

## Diagnosis

Not the genset build: a bare pandapower 3.1.2 net reproduces it. `shortcircuit/ppc_conversion._add_gen_sc_z_kg_ks`
sums the admittances of every `gen` on a bus and divides them by one K_G per bus, written per gen so the last
generator's wins. With 12.5 / 8 MVA, x''d 0.15 / 0.2, that K_G (the 0.2 machine's) gives exactly 137.80 MVA; in the
other unit order the bus takes the 0.15 machine's K_G and understates the sum. Fixed in `island_sc.machine_net` by
`fold_k_g_on_shared_buses`: on a bus with two or more gens, each gen's x''d and R are divided by
(1 + x''d sin phi_r) and cos phi set to 1, so pandapower's K_G is c_max U_n / U_rG for all and each impedance comes
out as its own K_G Z. Pinned in `tests/gridspine/test_island_sc.py` against the hand sum in both unit orders.

Follow-up: the GC-03 strength path builds gensets with `genset_machine` directly and keeps the bus-wide K_G:
`08h-strength-path-shared-genset-k-g.md`.
