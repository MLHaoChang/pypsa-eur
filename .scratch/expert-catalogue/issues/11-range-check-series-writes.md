<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 11 Run the catalogue range check on time-series writes

Status: done
Model: claude-sonnet-5-5
Review: GK B
Blocked by: none
Size: M
Source: expert-catalogue 01a-3a (GK B2 R6). Follow-up, not blocking 01a-3.

## What

01a-3a puts the hard ranges of `services/asset_schema/ranges.py` on every static write path: REST create, update and bulk, chat writes, previews, project changes, sensitivity cases, experiments and the Library applies. Time-series writes do not run the check yet:

- `*_t` uploads (user time series, `services/user_timeseries.py`);
- series edits from the asset drawer;
- the bulk series paths.

A series value of `standing_loss` above 1, or `efficiency_dispatch` at 0, reaches the solve as it does today.

## Acceptance

- Each series write path refuses the values `ranges.problem` refuses, with the same `value_out_of_range` kind and text, and has a test naming the path.
- A value equal to the stored one is never refused (C8, R4), and restores never check (R5).

## Done

`services/user_timeseries._reject_out_of_range_timeseries` runs `ranges.problem` on the series write paths: profile uploads (`_apply_profile_upload`), `PUT /timeseries/{component}/{attribute}`, `POST /timeseries/upload` and the chat `upload_timeseries` tool (it calls the upload route). `network_bulk.py` has no series path, so PR #2262's file is untouched. Tests: `tests/test_series_range_check.py`.

Exempt: `services/profile_gen/apply.py` `assign_profile` writes computed series whose attributes carry no hard range, so it is not hooked. The chat load-profile tool is not hooked either: `Load.p_set` has no hard range, and `_reject_nonfinite_timeseries` already refuses NaN and infinity there. On a multi-period network a flat upload is compared with the store on its timestep level (`_unchanged_cells`).
