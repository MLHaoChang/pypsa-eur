<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 10a The control-settings sheet is a download beside the packs

Status: done
Model: claude-opus-5-5
Review: GK A (engine: what is persisted, staleness); GK B and UX for the route and UI (coordinator routes)
Blocked by: 10 (S1, `converter_controls.csv`)
Size: M
Source: split from 10 by GK A (plan verdict on DC 10, S2 = option c). Severity: major.

## Problem

The AS-07 control-settings sheet (`pypsa-gui/backend/services/control_settings.py`) is built only inside
`sizing_loop_runner.run_sizing` from the solved hub, and written only when a caller passes `dyr_path`
(`sizing_loop_runner.py:738-747`). No caller in the app does, nothing persists `out["sheet"]`, and the campus
PSS/E, EMT and PowerFactory packs never see it.

## Acceptance criteria

- [x] The sheet (CSV and JSON, `control_settings.FORMAT`) is a download beside the packs, each row with its status
      (set / ok / flagged / not checked / needs EMT).
- [x] Its source is defined: the converged intent-comparison row the user picked ("chosen" is the user's pick, never
      "latest"), persisted with that row.
- [x] The copied sheet carries the intent-comparison input fingerprint; when the campus run's network no longer
      matches it, the pack listing marks the sheet stale by name.
- [x] Rebuilding the sheet on the fly from the current hub (so it could disagree with the pack beside it) is not
      used (GK A).

## Likely files

`services/compare/intent_table.py`, `routers/compare.py`, `services/control_settings.py`, the campus pack listing and
its download route (`routers/campus_electrical.py`), the hand-off card in the frontend.

## Comments

- Slice 1 (#2551): the pick persisted with its fingerprint (`services/compare/chosen_sheet.py`, `POST .../intent-comparison/choose`).
- Slice 2: `GET /api/campus-electrical/{name}/control-settings[/{file}]`, the sheet in the PSS/E listing with its state, and the pick action in the comparison table.
