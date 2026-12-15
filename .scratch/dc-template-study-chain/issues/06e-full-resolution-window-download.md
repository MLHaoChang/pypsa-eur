<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 06e Full-resolution download of one load window

Status: needs-triage
Review: GK B + UX
Blocked by: 06b-expert-settings-route-for-the-sub-second-load.md
Size: S
Source: 09 follow-up carried by 06b; GK B (98) agreed to file it rather than build it in 06b (2026-12-15)
Confidentiality: SAGC-1. Public grid codes and generic engineering only.

## What

The Expert "load series" download on the step-2 load card is the thinned series (at most 2000 points a window, `load_smoothing_view.MAX_POINTS`). A window at 0.1 s is 6000 samples for a 10-minute window and up to 36000 for a whole hour. Offer the full-resolution series of one window as a CSV, if users need it for an external dynamic study.

## Acceptance

- A read route serves one window of a current run at full resolution as CSV (no thinning), refused 409 when the run is stale or missing, re-checking the run's digest after reading (as `window_view` does).
- Cells a spreadsheet would read as a formula are escaped (`safe_cell`).
- Route-parity and not-via-chat fragments as the steward skill lists.
- The card offers it beside the thinned download only in Expert.
