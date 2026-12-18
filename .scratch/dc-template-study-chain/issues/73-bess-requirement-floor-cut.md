<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 73 BESS requirement above the LP becomes a floor cut

Status: needs-triage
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
