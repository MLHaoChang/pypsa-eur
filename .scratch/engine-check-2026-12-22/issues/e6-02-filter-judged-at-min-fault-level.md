<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-02 — The harmonic filter is judged only at the minimum fault level

Status: ready-for-human; partly done (#3358), checked 2026-12-30; left: The study does not read the lowest and highest grid fault levels entered on the project's grid connection; it uses only the one bus figure or an assumed one, so the lowest level stays assumed until typed into the campus file.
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

## As built

`gridspine/static/fault_range.py` finds the largest value over the whole range with a proof: on each interval of 1/S every order takes its own exact largest value, and intervals are halved until the limit is decided. `filter_range.py` applies it to current, voltage, duty and resonance; `harmonic_filter.py` calls it for every candidate and tolerance corner.

- An end counts as stated when its source mark says that somebody stated it (`schema.sources.is_assumed` says no): typed in the form, measured, datasheet or the project. The draft takes the project's one fault level as the highest and assumes the same for the lowest; without a project level both are assumed. Files from before the marks have both ends Assumed.
- An assumed end is no level to pass or fail at: the design is held to the stated end alone. A pass there is "not judged" until both ends are stated; a fail there stays a fail. With neither end stated, nothing passes or fails, and a set over a limit says that the level is only assumed.
- The filter block, the schedule and the export note ask for the missing end or ends by name.
- The harmonic voltage at the connection point is judged with the plant's current entering there and at each filter bus, and the worse counts. A set on the medium-voltage bus can cancel the transformer's reactance and lift the voltage, which the first view alone hides.
- The current distortion is judged the same way, with the plant's current entering at the filter's bus and at the connection point (`filter_range.worst_current`).
- A pass without background harmonics says that only the site's own emission was judged, in the row, on the page and in the schedule.
- Each level is held to the row of its own Isc/IL, and to both rows at an edge. A fail that rests on that alone says so, since IEEE 519 takes the row from the maximum.
- The sum of each order's own worst level is used for the duty first. Only when that is over a limit is the worst single level searched.
- A parallel resonance is followed between the two ends, so one that crosses an order only in between is found.

Open: the draft does not read the slack's `sk_min_mva` / `sk_max_mva` yet (`producers/campus.py`).
