<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-22: both sizing loops can say "met" without the project's common-cause groups

Status: ready-for-agent
Rank: A (proposed)

## The fault

A user can store common-cause groups: units that can fail together. The Monte Carlo run on the Reliability tab counts them (`ram_inputs.apply_to_fleet`). The coupling loop and the margin loop do not. They only record "1 common-cause group stored, not modelled here" in `common_cause_note`, and still say "met".

## Measured

Three 30 MW engines (outage rate 2 %, repair 24 h) for a 60 MW load, one group over all three with a beta of 0.1. Goal 15 h/yr, 2,000 draws, seed 1:

| Study | Shortfall | Verdict |
|---|---|---|
| Monte Carlo run | 23.3 h/yr (14.1 to 32.4) | missed |
| Coupling loop | 7.0 h/yr | **met** |
| Margin loop | 7.0 h/yr | **met** |

Reproduction: `repro/e22/loop_met_without_the_groups.py`.

Until this is fixed, both loops say "not decided" on such a project (E4-13, part A).

## Fix

Both loops put the groups on each plan's fleet with the same `apply_to_fleet` as the run. A group that the fleet refuses, or a file that can't be read, refuses the loop as it does the run. The two-area sampler has no shared events, so behind a grid whose units can fail the verdict stays "not decided", as in the run.

Check that a group stays valid while the loop changes sizes, and that a loop's stored "met" from before is marked as corrected.
