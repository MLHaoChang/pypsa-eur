<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 83 PSS/E: a machine's ZX equals the X''d of its .dyr record

Status: needs-triage
Review: GK A
Blocked by: 47 PR 2 (#3062)
Blocks: 47 PR 3
Size: S
Source: GK A (69) ruling R5 on #3062
Confidentiality: SAGC-1. Public grid codes and generic engineering only.

## What

`write_raw` writes ZR = 0, ZX = 0.15 pu for every machine, whatever X''d its `.dyr` record has. PSS/E users' guidance
is that the two must be equal, so a run with a genset can start from a wrong state. Set ZX = X''d for every machine with
a `.dyr` record, in the test battery's scripts as well as the system cases', since both read the same kind of RAW.
#3062 only lists the 0.15 as assumed (`psse_system_cases.not_held`).

## Acceptance

- Each synchronous machine's ZX is its own X''d, on its own MBASE; a test compares the two files machine by machine.
- Golden bytes that move are recomputed on master and on the branch.
- The "assumed" ZR, ZX entries of those machines go.
