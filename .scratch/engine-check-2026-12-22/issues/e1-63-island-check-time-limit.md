<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-63 The island check stops after 60 s where a full year needs more

Status: ready-for-agent
Rank: B (no wrong figure: the check names the time limit and gives no verdict)
Review: GK A + GK app + second pass
Blocked by: #3408 (E1-60)
Builder: fresh session
Source: measured in #3408, 24 December 2026

## Problem

The check of the plan as built has 60 s for its rows and its solve, because the run that starts it holds its place for 90 s. A site with three buses, 8,760 hours, line losses and a critical load that changes every hour needs 141 s. Batteries on several buses take the slower way and can need longer still.

The owner puts accuracy before speed (ACCURACY-FIRST-1) and allows 24 h for the whole integrated run (RUNTIME-24H-1).

## To do

1. In the integrated design the check takes its time from the run's shared deadline, not a limit of its own.
2. Started by itself, the check runs as a background job with progress and a stop button, and no request waits for it. Reuse the solve queue. Default limit and wording with GK app and UX.
3. A check that was stopped or reached a limit stays "no verdict".

## Acceptance

- [ ] The 8,760-hour case with losses and a changing load gets its verdict, and the same one as without a limit.
- [ ] Nothing else waits while it runs (page, chat, other projects).
- [ ] The six island templates keep their verdicts.
