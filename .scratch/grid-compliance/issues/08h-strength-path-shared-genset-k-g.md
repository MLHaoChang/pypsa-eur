<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-08h The strength study's gensets on one bus take one bus-wide K_G

Status: needs-triage
Model: claude-opus-5-5
Review: GK A
Blocked by: none
Size: S
Type: bug
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A2, gridspine)
Owner decision: GC-SCOPE-1, GC-TEXT-1
Likely files: `gridspine/drivers/campus_study.py`, `gridspine/static/strength_outages.py`, `tests/gridspine/test_campus_study.py`

**Confidentiality (GC-TEXT-1).** Cite only the public grid code (SAGC / TRGC by SE / NGSA) and generic engineering.

## Why

Found in GC-08f. pandapower sums the admittances of every `gen` on a bus and divides them by one K_G per bus,
the last generator's, so two gensets of different x''d (or cos phi) on one bus get the wrong IEC 60909
correction: above or below the hand sum of admittances depending on unit order (about +1.8 % / -0.9 % with
12.5 / 8 MVA, x''d 0.15 / 0.20). GC-08f fixed the island and switchgear fault levels by folding each machine's
own K_G into its impedance in `island_sc.machine_net` (`fold_k_g_on_shared_buses`). The GC-03 strength path
(`campus_study._gc03_strength`) builds its running gensets with `island_sc.genset_machine` directly, not through
`machine_net`, so it keeps the bus-wide K_G. When the bus takes the larger of the K_G values, the
fault level at a bus with shared gensets is understated, and SCR / ESCR / WSCR there with it: the unsafe side.

## What to build

Apply the per-machine K_G on the strength path's short-circuit copy (after the template write-back, so the
parameter table and `_gc03_templates` keep the as-built x''d and cos phi), or route it through `machine_net`.

## Done when

- A test pins two running gensets of different x''d on one bus in the strength study's fault level against
  the hand IEC 60909 sum of admittances, in both unit orders.
- The strength study's parameter table still shows each genset's as-built x''d and cos phi.
