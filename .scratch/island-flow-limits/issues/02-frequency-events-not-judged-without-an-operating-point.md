# 02: Frequency events that are not judged can read as passed

Status: ready-for-agent

Found while tracing who uses `viable` for issue 01. By reading, not run.

## The fault

`_study_hour` in `gridspine/static/frequency.py` studies E2, E3 and E5 from the island operating point. When `island_flow` says the hour is not viable, it skips them (`continue`) and writes no row. E1 still runs, on the lossless import.

If that E1 passes, nothing marks the hour in the frequency results:

- `failing_hours` in the frequency summary (`gridspine/drivers/campus_study.py`) lists only hours with a failing event row, so the hour is missing there.
- No frequency cut for E2, E3 or E5 is derived for the hour.
- The search for grid-forming settings can report settings as achievable without having judged those events.

The hour is still listed as not viable in the losses table (`i4_viable`, `i4_reason`), and in `not_viable_hours` when the island-hours study covers it.

## What to build

- One row per event that was not judged, with the reason, in place of a missing row. `_not_applicable` already does this for E1 with the tie open, but "does not apply" and "could not be judged" must stay apart: only the first counts as no objection.
- The summary names the hours with events that were not judged.
- The settings search does not call a setting achievable while an event of a studied hour was not judged.
- The app report and its pages show "not judged" and never count it as a pass (`pypsa-gui/backend/services/campus_island_report.py`, the summary keys in `run_actions.py`, the frontend).

- E1 on the lossless import does not pass either when the island flow is not viable: the island it assumes does not hold. A fail stays a fail; a pass becomes "not judged", with the reason from `island_flow`.
- "Achievable" needs every selected hour judged for every event that applies. An event that does not apply (tie open, no solar) does not hold it back.
- The cuts name the hours they could not use.
- Before building: send GK GridSpine the list of readers.

## Tests

- An hour whose E1 passes and whose island flow is not viable: "not judged" rows, the hour is named in the summary, and no "achievable" verdict.
- An hour with the tie open is still "does not apply" for E1.
- One hour that is not viable beside one that passes, read through the summary, the settings search and the app report.
- Before and after for the six templates with an island file.
