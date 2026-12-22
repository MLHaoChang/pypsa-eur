<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E7-07 (B): the grid model marks every value "assumed", also the ones the solve gave it

Status: needs-triage
Area: E7 chain, input sources (SOURCE-FLAG-1)

The drafted campus file gives each value a source, but always the same one. A battery of 7.519 MW that the solve sized, a load's peak from its profile, a short-circuit power of 250 MVA nobody has confirmed and an assumed genset inertia all read `assumed`. The user cannot see which values follow the plan and which they still have to check.

All 81 kinds of value in the three templates' files carry that tag (`harness/e7_sources.py`). By where they come from:

| Really | Values |
|---|---|
| Result of the solve | unit `p_mw`, `e_mwh` |
| Taken from the plan's own inputs | load `p_mw`, the agreed connection `p_connection_mw`, voltages |
| Calculated from an assumed value | unit `s_mva` (from the power factor), transformer `sn_mva`, cable `max_i_ka` |
| Default without a source | `sk_max_mva`, `sk_min_mva`, `rx_*`, cable length 0.01 km and its R and X, transformer `vk_percent`, all machine and island dynamics, frequency limits |

The frequency and the bus voltages carry no source at all.

**Can they be changed?** Yes, in the campus file; Export and import keep them, Save As and scenarios do not (E7-05).

**Line.** `gridspine/producers/campus.py:186` `_t()`, and `:228` for the island defaults.

**Fix.** `_t(value, source)` with "result of the solve", "from the project", "calculated, from assumed values" and "default"; the file's schema accepts them; the Grid page shows them. Test: in a drafted file, each built unit's `p_mw` reads as a result and `sk_max_mva` as a default.
