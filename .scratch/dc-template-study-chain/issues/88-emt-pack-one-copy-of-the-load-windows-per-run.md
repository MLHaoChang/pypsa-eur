<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 88 Every bundle of a campus run holds its own copy of the load windows

Status: needs-triage
Review: GK A
Blocked by: 50 (PR-2)
Size: S
Source: GK A (74) on DC 50 PR-2 (#3108), 2026-12-22

## Problem

A campus run writes one EMT pack per island critical hour. Each holds the same `playback/window-<i>.csv` files, sample for sample, so the run's size grows with the number of hours.

## Evidence

Measured on the test campus (3 bundles), from the stored runs through `campus_electrical_service._psse_bundles`:

| Load windows | One bundle | Three bundles | Time to write all |
|---|---|---|---|
| 3 at 0.1 s (default) | 4.5 MB | 13.5 MB | 1.8 s |
| 24 at 0.02 s (the most the settings allow) | 178 MB | 535 MB | 25 s |

Only `playback/windows.csv` can differ between bundles: it names the pack's load elements and their dispatch-hour total.

## Proposed fix

Keep one copy of the window files per run and put them into each pack when it is downloaded, so a downloaded pack stays complete and its manifest's checksums still hold.

## Acceptance criteria

- [ ] A run stores each window once, whatever its number of bundles.
- [ ] A downloaded bundle holds the same files, byte for byte, as before the change, and the read-back accepts it.
- [ ] Every window is still written sample for sample (ACCURACY-FIRST-1).
