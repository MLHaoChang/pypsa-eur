<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 — Dark-theme findings from the solved-project shots (THEME-LIGHT (d))

Status: done
Type: bug
Review: UX 42
Source: UX 42 review of PR #2426 (shots in `.scratch/theme-light/shots-d/`, `dark-*.jpg`)

## Findings (app fixes, not part of #2426)

1. Toasts stay light in dark mode (`dark-toast`, `dark-crashed`, `dark-timeseries`).
2. The all-zero Export heatmap in `dark-load-profile` is near-invisible.
3. In `*-timeseries` the load names are truncated and the toast covers the table.

## Done when

Each is fixed (or split into its own issue), with new light and dark shots of the screen, reviewed by UX. Mind the open PRs that touch results pages before editing them.

## Outcome

1. Toasts: already token-driven since PR #2454 (`ToasterHost` uses `--color-panel`/`--color-text`); the shots predate it. Re-shot in light and dark: no change needed.
2. All-zero Export map: cells use a neutral axis-ink fill (`ZERO_MAP_FILL`) and a line says "Export is 0 MW in every hour of this window."
3. Time-series library: the component list is `w-72` (was `w-56`) and names carry a `title`. The toast covering the table is the transient bottom-right toast, left as designed (split: none needed, it auto-dismisses).

Shots: `.scratch/theme-light/shots-e/zero-heatmap-and-toast-{light,dark}.small.png` (real `Heatmap` and `ToasterHost` rendered in a throwaway harness; no backend available to shoot a solved project).
