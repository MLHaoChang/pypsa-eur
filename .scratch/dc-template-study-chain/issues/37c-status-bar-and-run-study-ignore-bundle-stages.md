<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 37c Status bar and Run study ignore a running bundle stage

Status: ready-for-agent
Model tier: sonnet
Review: UX
Blocked by: none
Size: S
Source: UX (54) on #2860 (DC 37 PR5); follows #1761 (ao)
Confidentiality: SAGC-1. Generic engineering only.

## What

While a scenario-bundle stage runs on a future ("Three futures"), the Expert study-chain card says Running, but the bottom-left status bar says "Idle" and Run study looks enabled (the header shows "1 run active" only while a queued solve job exists). The app's solver status does not know about bundle stages.

## Acceptance

- The status bar shows the bundle run (a running word, not "Idle") for as long as any stage of the bundle runs.
- Run study is disabled with a visible reason while a bundle run is active, as #1761 asks.
- Both clear when the run is done, failed or stopped.
- Shots: the real app, a future mid-run, light and dark, `.small` only.

## Files

Paths are relative to `pypsa-gui/frontend/` unless they start with `.scratch/`.

`src/components/StatusBar.tsx`, the header Run study control, `src/api/scenarioBundle.ts` (the run's status), `src/components/studyChain/stageChain.tsx` (reads a running row today).

## Surfaces

- Status bar, header Run study, Expert study chain.
