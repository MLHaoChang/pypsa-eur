<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 — Dark-theme findings from the solved-project shots (THEME-LIGHT (d))

Status: ready-for-agent
Type: bug
Review: UX 42
Source: UX 42 review of PR #2426 (shots in `.scratch/theme-light/shots-d/`, `dark-*.jpg`)

## Findings (app fixes, not part of #2426)

1. Toasts stay light in dark mode (`dark-toast`, `dark-crashed`, `dark-timeseries`).
2. The all-zero Export heatmap in `dark-load-profile` is near-invisible.
3. In `*-timeseries` the load names are truncated and the toast covers the table.

## Done when

Each is fixed (or split into its own issue), with new light and dark shots of the screen, reviewed by UX. Mind the open PRs that touch results pages before editing them.
