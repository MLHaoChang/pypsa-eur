<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# UX items carried from the DC data-request UI review (#2403)

Status: done
Type: polish (formatting, wording)
Review: UX
Found by: UX (42) review of #2403 (merged), carried forward; ticketed by the coordinator 2026-12-09.

## Items

- Expert table value formats are inconsistent (units and rounding differ row to row).
- Labels are lowercase where the rest of the Expert tables use sentence case.
- The "Moves the result (expected)" cell wraps.
- `AssumptionsBehindResult.tsx:284` uses `text-text-muted`; use `text-muted`.

## Resolution

`text-text-muted` at `AssumptionsBehindResult.tsx:284` was already `text-muted` on master. Values go through one formatter and labels are sentence case (`data_gaps.py`); the "Moves the result" cell is `whitespace-nowrap`.
