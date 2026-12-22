<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Small wording slips in Guided

Status: needs-triage
Severity: polish
Area: E2E 1, data centre, Guided (2026-12-22)

## What happened

(a) Loads & demand, one default left: "This section waits on these default". (b) Staged plan, Operation tile: "its cost is in the yearly cost above", but the figure above is the cost over the plan. (c) Tour: "ten numbered sections ... visits each in order" beside "1/9". (d) `_horizon_words` prints "2027-2035" where the last period runs 10 years, to 2045 (code review).

## Cause

Copy.

## Suggested fix

Reword; (d) touches `eh_report.py`.
