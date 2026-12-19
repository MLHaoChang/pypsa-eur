<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 73b The adequacy Monte Carlo reads a split Store's role through store_role

Status: needs-triage
Review: GK A
Blocked by: 73
Size: S
Source: GK A (62) plan GO on 73, condition D2 (two readers, one fleet)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

From 73, the four-stage BESS table and the sizing loop's BESS floor rows read a split Store's battery role with
`bess_roles.store_role`: an explicit `eh_bess_role` wins, and an unset Store flagged `smoothing_tier` reads as
load side. The adequacy Monte Carlo readers still call `bess_roles.role_of`, so the same Store reads as unset
there (reserve and shifting, hourly discharge credited):

- `services/adequacy/mc.py` (the storage walk's `hourly_credit`)
- `services/adequacy/portfolio.py` (the MC network fingerprint's role columns)
- `services/adequacy/critical_feeders.py`

Move them to `store_role` so one fleet has one role, and state the MC before/after on the DC template.

## Acceptance

- A smoothing_tier Store with no role gets no hourly discharge credit in the MC walk (test)
- The MC fingerprint hashes the derived role, appended only when a Store's role is derived (byte-equal otherwise)
- Template before/after MC results stated
