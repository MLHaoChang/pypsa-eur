# MATPOWER: a rating of 0 is no limit, and the generators' set output is not read

Status: ready-for-agent; partly done (#3316), checked 2026-12-30; left: The rating-of-zero problem is fixed, but importing a MATPOWER file still ignores the generators' set power output.
Severity: major
Area: grid (rest of `.scratch/walkthroughs/e2e-2026-12-22/grid/issues/03-matpower-export-import-drop-data.md`)

## Slice 1: ratings (done with this file's first pull request)

Rulings of the gatekeeper of grid issues 01 to 03:

- Import: a rateA of 0, `Inf` or none is no limit. The branch gets `assumed_rating_mva(max(L, baseMVA), kV of both ends)`, L the load in service, and `s_nom_source` "assumed"; the others read "file". A negative rating or NaN is refused, with the branch's name. rateB and rateC stay unread.
- Export: decided on the marker, not on `is_assumed()`, which is false for an extendable branch. A line with a rating of 0 that nobody assumed is named in the file and in the change log.
- Edits: when an edit turns "assumed" into "file", a transformer's r and x are multiplied by new/old rating, g and b divided by it, so the impedance in ohms stays. Not for a field of the same edit, not for a transformer with a `type`, and not for a rating that was stated before.

## Slice 2: the generators' active power (open)

The import does not read Pg. It must not change the optimised dispatch: PyPSA fixes a unit's dispatch from `p_set` as soon as any unit has a `p_set` series.

- Test: with a `p_set` series on another unit, the dispatch is the same with and without the imported Pg.
- If a static `p_set` can't meet that, send the gatekeeper a proposal before building it.

## Also seen

PyPSA states a transformer's `model` as `" Input (required)"`, with a space first. Every check of the form `startswith("Input")` passes it by. Slice 1 fixes the one in `network_crud._merge_partial_update`, where each edit turned a pi circuit into a T circuit. The two Excel ways lost it as well: the input workbook did not write it, and the reader of both refused it by name. That is fixed in the pull request on top of slice 1, with one round trip over every transformer field for each way out and in (`tests/test_transformer_round_trip.py`).

The same test found that both Excel ways lost the mark of an assumed rating, so that it came back as a real one. The workbook now names the number with the mark ("assumed 250.0"): a rating typed over it reads as stated.
