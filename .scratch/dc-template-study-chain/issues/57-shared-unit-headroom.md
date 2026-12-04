<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 57 One shared per-unit headroom for the operating reserve and SCUC

Status: needs-triage
Review: GK A
Blocked by: 04, 22
Size: S
Source: GK A (45) ruling on issue 22, condition S2 (option A)

## What

The operating reserve (`services/solver/operating_reserve.py`, `add_rows`) builds its dispatchable headroom inline as one
aggregate expression. SCUC (`services/solver/scuc.py`, `add_rows`) needs it per unit, so it mirrors the same four
generator cases and three storage forms. A parity test (`tests/test_scuc.py::test_the_response_forms_match_the_operating_reserve`)
pins the two together for now.

Extract a shared per-unit `unit_headroom` from `operating_reserve.py` after DC 04 (battery roles, which edits that file)
merges, and have both rows use it, so the forms live in one place.

## Acceptance

- One per-unit headroom function, used by both rows
- The operating reserve's existing tests and the SCUC tests pass unchanged; the parity test becomes redundant and goes
- No template result changes
