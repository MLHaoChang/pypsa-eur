<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-24 A relay on a transformer has no side, and its verdict can be wrong both ways

Status: ready-for-agent
Rank: A (proposed)
Size: M

**What.** A campus relay names a branch, a fault bus and a pickup. When the branch is a transformer, nothing says on which side the relay's current transformers sit. The engine picks a side without saying so, and not the same one for the two checks:

- phase relays: always the high-voltage side;
- earth-fault relays: the side with the earthed star, or the high-voltage side when both stars are earthed.

**Example.** A 2 MVA 20/0.4 kV transformer (Dyn5, star earthed) in an island fed by one 12.5 MVA generator set. Fault on the 0.4 kV bus, both pickups 1 kA, so the relay needs 1.5 kA. "By hand" is a calculation in the three phases, without sequence networks.

| | Engine | High-voltage side, by hand | Low-voltage side, by hand |
|---|---|---|---|
| Phase current | 0.647 kA, "protection blind in island" | 0.647 kA, blind | 32.36 kA, sees it |
| Earth current | 35.27 kA, "sees the earth fault" | 0 kA, blind | 35.27 kA, sees it |

- A relay on the high-voltage side is said to see an earth fault that it cannot see: the delta winding passes no earth current.
- A relay on the low-voltage side is said to be blind for a phase fault that it sees twenty times over.

**Two more numbers mix the sides.** The bypass current is the total on one side minus the relay's current on the other: 31.7 kA here, where nothing bypasses the relay. The reason shown is "blinded by infeed that bypasses the relay". The grid-to-island ratio, which decides whether a second setting group is needed, reads 73.5; both currents on one side give 1.5.

**Lines.** `gridspine/ingest/campus.py` `_relays` (no field for the side); `gridspine/static/island_sc.py` `_relay_current` and `relay_check`; `gridspine/static/island_sc_seq.py` `solve_fault` (the branch rows) and `earth_fault_relay_check`.

**Not affected.** Relays on cables: all of their currents agree with the calculation by hand.

**Fix, proposed.** A field `side` (`hv` or `lv`) for a relay on a transformer. Both checks give the current on that side, and the bypass and the ratio compare on the fault's voltage. A file without the field is not judged: "State on which side of the transformer this relay measures."

**Test.** The table above, both sides, both checks.

Repro: `repro/e2_faults_in_phases.py`, function `relay_side`.
