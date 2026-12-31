<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-15a Voltage tolerance of low-voltage networks (6 % or 10 %) as an input: design with its conditions

Status: not started, no branch. Its base (#3204, `gridspine/static/voltage_factor.py`: `c_factor(vn_kv, case)`, `C_LV`) is on master. GK GridSpine agreed to the design on 25 December with these conditions:

1. A field of the campus file. Only 6 or 10 is accepted; 5, "6", true, 0.06 and an empty value are refused by name when saving.
2. Without the field: 10 %, marked "assumed". The app, a template or a draft never fills in 6 %, and a stated value survives a new draft.
3. A file without the field does not make a stored run out of date.
4. Every reader uses it, for the largest and the smallest current: ratings, switchgear purchase, the joint equipment choice, relays, island fault levels, switch positions, K_G and K_T. A test shows that none of them keeps 10 %.
5. The limit is the bus's own nominal voltage, up to 1 kV. K_T takes the factor of the transformer's low-voltage side. Test at 0.4, 0.69, 1.0 and 10 kV; above 1 kV nothing changes.
6. One test by hand per value: a 400 V bus behind one transformer, largest and smallest Ik'' with K_T written out.
7. The fault table, the list of assumptions and each hand-off file name the tolerance and whether it is assumed. The PSS/E and EMT files use the same value.
8. The help text says "Ask the operator of the low-voltage network" and that 6 % gives lower maximum currents.

Review: GK GridSpine. E2-15b (six other rating assumptions as settings) is separate: branch `claude/rating-assumptions-inputs`, next step in `.scratch/engine-check-2026-12-22/e2-15b-next-step.md` there.
