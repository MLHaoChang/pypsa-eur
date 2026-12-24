<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 86 The load card shows one window's series under another window's hour

Status: ready-for-agent
Review: GK A
Blocked by: #3053 (it edits the same view)
Size: S
Source: found in DC 50 PR-2, 2026-12-22

## Problem

A smoothing run keeps its windows in time order (`load_smoothing._consecutive`), the load profile in the order of its events. `load_smoothing_view.state_view` and `window_view` pair the two by index, so when the orders differ the card labels one hour's load, POC and battery series with another hour's time and event.

## Evidence

- `window_view`: `row = rows[i]` (load profile manifest) beside `_read_window(project_dir, files[i])` (smoothing manifest).
- Measured on master c36b9dcf with the fixture of `test_load_smoothing_view.py` (two windows): the card's peak load is 53.840 MW for the hour 2028-07-18T15:00, whose own window peaks at 64.957 MW, and the reverse for 02:00.

## Proposed fix

Match on the snapshot: the smoothing manifest's `schedule` names the hour of each file in the order of `windows` (`services/emt_playback.py::_window_file` does this for the EMT packs).

## Acceptance criteria

- [ ] With two windows whose event order is not their time order, each window's series is the load profile's of its own hour.
