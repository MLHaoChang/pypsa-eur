<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 73 BESS requirement above the LP becomes a floor cut

Status: ready-for-agent (needs a GK A plan GO before code)
Review: GK A
Blocked by: 19
Size: M
Source: GK A (57) plan verdict on DC 19 PR 1 (F1)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

DC 19 PR 1 reports the four-stage BESS requirement next to what the solved network holds and names the shortfall, but adds no cut. When the requirement is above the solved plant (power, usable energy or inverter MVA of a role group, or strings), the sizing loop should propose a floor cut so the next round buys it, through `sizing_loop.CUT_DIRECTIONS` (floors only rise).

Also settle where the sizing loop's split stores carry their battery role: `bess_roles` tags StorageUnits, and a split `Store` without `eh_bess_role` reads as unset (generation side), so the load-side group of a sizing-loop table holds no unit until the stores are tagged.

## Acceptance

- A table shortfall becomes a floor cut and the next round closes it (test)
- Template before/after results stated (MONEY-YR-SEED-1 pattern)

## Triage (GK A (62), 2026-12-19)

Ready: its blocker, 19, is done. Plan conditions for the GK A plan GO:
- T1: each new key enters `sizing_loop.CUT_DIRECTIONS` as "floor", so `merge_cuts` never loosens it. A test shows that a lower proposal leaves the held floor alone.
- T2: the cut enters the round's input fingerprint, appended only when present (the AS-02 pin).
- T3: a run with no shortfall is byte-equal to master. Pin it with a literal or with master's function.
- T4: one owner for a split Store's battery role. Today `split_storage.add_split_storage` moves `eh_bess_role` to the Store, but the sizing loop's own stores do not, and `bess_roles` reads StorageUnits. The plan names which module owns reading the Store role, with a test that the table's load-side group holds its units.
- T5: the integer string count is rounded up, never down, with a hand case.
