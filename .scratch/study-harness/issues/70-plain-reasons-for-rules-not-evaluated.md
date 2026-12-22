<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 70 Plain words for why a rule was not evaluated

Status: needs-triage
Review: UX
Blocked by: none
Size: M
Source: UX review of integrated-design issue 28, 22 December 2026

## Problem

The run monitor prints "not evaluated" for a rule that could not be judged, but shows the reason only for `process.motor_start` (`REASON_IN_WORDS` in `RunMonitor.tsx`). The reasons of the other rules contain internal words, for example `not_applied: the run's captured solve was not applied to the project`, so they stay hidden. The user sees that a check was not made, but not why.

## Wanted

Each reason that `run_gates.py` and its profile modules can return is one or more plain sentences, and the run monitor shows it for every rule.

The summary line below the stages ("2 rules did not pass") says "were not evaluated" when that is the case.
