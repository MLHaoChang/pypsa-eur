<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 73c A refused Store role on the grid side still certifies the study

Status: needs-triage
Review: GK A
Blocked by: 73b
Size: S
Source: GK A (63) N1 on #2953 (DC 73b), non-blocking
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

From 73b the adequacy Monte Carlo's storage walk (`mc.snapshot_inputs`) refuses a split Store whose explicit
`eh_bess_role` takes no smoothing while the Store is flagged `smoothing_tier` (`bess_roles.store_role_source`,
ValueError by name). On the hub side that refusal stops the study. On the grid side, `eh_stages` (the grid-area
snapshot, about `services/adequacy/eh_stages.py:848-863`) catches every exception other than `OutageRateError`
and turns it into a v1 scope note ("grid-side snapshot refused (...) — its Links see an unbounded surplus"), so the
study still certifies on an unbounded grid surplus.

A contradictory role is bad input data, the same class as a bad outage rate, which that block already re-raises
(review of PR #55: falling back to an unbounded grid would certify on optimistic inputs).

## Acceptance

- A grid-side split Store with a contradictory role refuses the study by name, as on the hub side (test)
- Other grid-side refusals keep their current scope note unless triage decides otherwise
