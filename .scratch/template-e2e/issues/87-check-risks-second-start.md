<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# "Check risks (FMEA)" looks enabled while a check runs

Status: needs-triage
Model: claude-opus-5-5
Review: UX
Blocked by: none
Size: S
Type: task
Source: UX (47) follow-up on #2671 (te 59 item 2), 2026-12-12; predates that PR

## What to build

On the Guided Improve card, "Check risks (FMEA)" still looks enabled while a sweep is running. Check what a second start does. It should be disabled, with the reason stated beside it (the running check), never a bare 409.

## Acceptance criteria

- [ ] While a sweep runs, the start control is disabled and says why.
- [ ] A test covers the running state, and that no second start request is sent.
