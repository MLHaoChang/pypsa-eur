<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 73d Readiness shows a role the engines refuse

Status: needs-triage
Review: GK A
Blocked by: 73b
Size: S
Source: GK A (63) N2 on #2953 (DC 73b), non-blocking
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

`eh_readiness._bess_roles` reads each battery with `bess_roles.role_of`, and from 73b looks up whether a split
Store's role is derived with `store_role_source` inside `except ValueError: pass`. A split Store with an explicit
role that takes no smoothing while it is flagged `smoothing_tier` is a contradiction: the four-stage table, the BESS
floor rows and the adequacy Monte Carlo (walk and pocket supply) all refuse it by name. Readiness instead shows the
explicit role as set, with no gap, so the Site card reads as ready while every engine refuses the network.

## Acceptance

- Readiness names a contradictory split Store (a gap or a flagged entry, by name), never a set role (test)
- The Site card's battery-role row shows it (vitest), with UX's OK on the wording
