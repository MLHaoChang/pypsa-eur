<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-13 The island relay check adds fault currents that cannot flow together, and says a relay sees the fault

Status: fix in #3142 (open)
Rank: A
Size: M

**What.** Two sums in the island's minimum case are too high.

1. The relay check works out each genset's fault current as if it were the only source, then adds them. All gensets feed the same cable, so together they give less.
2. The whole converter current is added at the fault. Part of it flows back into the gensets. The bus table's minimum has this error too; its maximum does not.

Gensets of 12.5 MVA and one grid-forming battery on a 20 kV bus, fault at the end of a cable (0.2 + j0.12 ohm/km):

| Case | Relay check, initial current | Bus table, minimum | Sequence solver, same run | By hand |
|---|---|---|---|---|
| 5 km, 4 gensets | **8.148 kA** | 5.146 | 5.146 | 5.146 |
| 5 km, 2 gensets, 40 MVA battery | **5.344 kA** | **4.733** | 4.388 | 4.388 |
| 10 km, 2 gensets, 40 MVA battery | **4.733 kA** | **3.843** | 3.260 | 3.260 |

After decay at 0.1 s the relay sees, in the last two cases, 4.278 and 3.954 kA by the check, and 3.609 and 2.874 kA by hand. With a pickup of 2.5 and 2.0 kA and the factor 1.5, 3.75 and 3.00 kA are needed. The check says "sees the fault" in both; right is "protection blind in island" in both. With one genset and no converter the check is right.

**Who sees it.** The island relay table, the island's minimum fault currents, and the grid strength of the island (`island_scr`, `frequency.py:1028`), which is read from them.

**Line.** `gridspine/static/island_sc.py`: `_relay_current` (loop "every genset alone", then `current_source_fault`) and `_island_min` (`out[name] += current_source_fault(...)`).

**Fix.** Use the solver that is already there and right: `island_sc_seq.solve_fault(..., "3ph")` holds every source at once. The relay needs its branch current and each genset's own share for the decay. The earth-fault relays already work this way.

**Test.** The table above, for the relay check and for the bus minimum; and the two verdicts.
