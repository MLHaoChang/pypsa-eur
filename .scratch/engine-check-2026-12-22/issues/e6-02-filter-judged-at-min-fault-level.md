<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-02 — The harmonic filter is judged only at the minimum fault level

Status: needs-triage
Rank: A
Area: E6

## What is wrong

Current distortion after the filter is computed with the grid at its minimum fault level only. Without a filter that choice is strict. With one, a stronger grid has a lower impedance and takes a larger share of the harmonic current away from the filter, so the maximum level is the worse case. The note that the screen is stricter than the standard is then untrue.

## Reproduction

`repro/e6/e6_02_filter_max.py` (run from its own folder with `PYTHONPATH` = `pypsa-gui/backend` and the repo root).

Hand nodal solve against the engine's chosen set. TDD in %.

| Fault level min / max, MVA | Chosen, Mvar | Engine | Hand at min | Hand at max | Limit at max |
|---|---|---|---|---|---|
| 500 / 900 | 7.05 | 3.873 pass | 3.873 | **5.015 fail** | 5 (Isc/IL 19.1) |
| 400 / 700 | 5.70 | 3.574 pass | 3.574 | 4.580 | 5 |
| 400 / 600 | 6.40 | 3.744 pass | 3.744 | 4.528 | 5 |
| 600 / 1500 | 12.50 | 3.734 pass | 3.734 | 5.747 | 8 (Isc/IL 30) |

TDD is understated by 21 to 54 % of the shown value. The one flipped verdict is by 0.3 % of the limit. Second route: the engine's own `grid_transfer` at the maximum level.

## Who sees it

Campus study filter block, equipment schedule filter line, study report.

## Line at fault

`gridspine/static/harmonic_filter.py` 832 (`grid_transfer(… site.sk_mva …)` in `_judge`).

## Fix

Judge TDD and filter duty at both fault levels, each with its own Isc/IL band, and take the worse. Correct the note.

## Test

The 500/900 MVA case must not choose 7.05 Mvar. It fails today, so it stays out of the suite.
