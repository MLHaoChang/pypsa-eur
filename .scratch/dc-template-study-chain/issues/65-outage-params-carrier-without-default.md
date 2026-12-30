<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 65 A unit with no FOR on a carrier with no default is credited at full capacity

Status: needs-triage; partly done (#3264), checked 2026-12-30; left: Equipment with no failure data is still counted as never failing; several reports now say so, but the quick screen and the reserve margin only count it, and no per-engine test exists.
Review: GK A
Size: S
Source: follow-up from issue 03 (fuel-cell candidate), GK A review of PR #2407
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

`services/adequacy/occurrence.py` `resolve_outage_params` falls back to a per-carrier default when a unit has no forced-outage rate of its own. A carrier with no default (for example `H2`) leaves the unit's outage data missing, and the adequacy engines (COPT, Monte Carlo, RBD, ELCC, reserve margin) then treat it as never failing, so it is credited at full capacity. Issue 03's fuel cells carry their own FOR and MTTR, so they are not affected; a user-added unit on such a carrier would be.

## Acceptance

- A unit with no FOR on a carrier with no default is either refused with a named error or given a stated, ledgered default; it is never silently credited at full capacity.
- A test per adequacy engine shows the chosen behaviour.
