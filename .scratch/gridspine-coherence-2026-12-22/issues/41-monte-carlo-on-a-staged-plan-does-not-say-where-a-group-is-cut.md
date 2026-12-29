<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 41 The Monte Carlo on a staged plan does not say in which periods a group is cut

Status: ready-for-agent
Size: S
Review: GK A; UX for the words
Source: review of #3502, 2026-12-29; read in the code, not reproduced in the app. GK A2 (14) asked for the issue.

## What

On a plan built in stages, `apply_to_fleet` applies each common-cause group once, to the fleet of the whole horizon. When only one member stands in a period, the group still counts in "k of g common-cause groups modelled", and nothing says that it shares nothing there.

GK expects only a missing sentence and no wrong figure, because each member's own share of time out stays the same.

## Acceptance

- [ ] First check GK's expectation on a small case: two units in one group, one of them built later. The period with one unit gives the same result as without the group, within the sampling error. If it does not, stop and take it to GK.
- [ ] The result names, per period, the groups that are cut, in the words of the failure table (#3502).

## Files

`pypsa-gui/backend/services/adequacy/mc_loop_runner.py` (`_common_cause`), `pypsa-gui/backend/services/adequacy/ram_inputs.py` (`apply_to_fleet`)
