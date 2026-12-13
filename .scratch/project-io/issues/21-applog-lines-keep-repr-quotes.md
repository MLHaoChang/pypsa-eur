<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 21 appLog lines in the Expert Log tab keep Python-repr quotes

Status: needs-triage
Review: UX
Size: S
Source: UX (48) follow-up from the review of #2688 (UI text: curly quotes around names)

## What

#2688 moves names in user-facing text to curly quotes, but the lines the backend writes to the app log and the Expert Log tab shows still carry repr quotes (`'L1'`), against review-ux.md's no-repr rule.

## Acceptance

- Log lines shown in the Expert Log tab name things with plain words or curly quotes.
- A guard test (e.g. `scripts/coord/repr_guard.py` or a backend test) covers the log writer; one Expert shot of the Log tab.
