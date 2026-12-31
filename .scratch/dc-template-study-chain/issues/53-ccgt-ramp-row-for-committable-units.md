<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 53 Ramp and start-up ramp rows for a committable unit

Status: needs-triage; partly done (#2372), checked 2026-12-30; left: The underlying ramp calculation is fixed, but the data-centre combined-cycle turbine still has no ramp limit, so it can reach full power in its start hour.
Review: GK A
Blocked by: 02
Size: M
Source: follow-up from issue 02 (PR #2310), GK A (43) F3; owner decision DC-CHAIN-D4-RAMP (ship 02 without ramp/start-ramp limits, disclosed)
Confidentiality: SAGC-1. Public grid codes and generic engineering only.

## What

Issue 02's CCGT ships with no ramp or start-up ramp limit. PyPSA 1.1.2's `define_ramp_limit_constraints`, with a plain extendable generator in the same component, drops a committable unit's status terms and uses another generator's `p_nom`. On `eh_datacenter` the row becomes p_t − p_{t−1} ≤ 4.0: the rooftop PV's 4 MW, under the CCGT's 8 MW minimum load. So with ramp rows set, the unit is never built or started. `ramp_limit_up=1.0` alone triggers it, on master too.

Repro: 4 snapshots, a load, 4 MW of PV, an extendable generator, and a committable generator with `ramp_limit_up=1`.

Patch or work around the ramp row for committable units, for example by writing our own ramp rows for committable generators through `build_lp_chain`, or by fixing it upstream and pinning the fixed version. Then set the pack's ramp (15 %/min) and the hot-start start-up ramp on the CCGT. Without a start-up ramp, the start hour may run at full output; a 0.5 h hot start caps it at about half.

## Acceptance

- The repro above gives the correct row (test).
- The CCGT carries ramp and start-up ramp limits from the pack, and the template still builds it at cheap gas (test).
- The `ccgt_ramp` and `ccgt_start_time_hot` ledger rows and the `_add_ccgt` docstring are updated.
