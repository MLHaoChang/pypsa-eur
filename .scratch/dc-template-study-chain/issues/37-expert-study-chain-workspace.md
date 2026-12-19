<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 37 Expert study-chain workspace

Status: done
Model: claude-sonnet-5-5
Model tier: sonnet
Review: UX
Blocked by: 01, 09, 12
Size: L
Wave: W4
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

One card per stage in Expert, grouped as UX-flow requires. Each card holds its run, its knobs, its artefacts (downloads) and its out-of-date state, with readiness listing Guided's to-check items (TE2E-17-RUN-1).

## Acceptance

- [x] Expert never shows less than Guided
- [x] No duplicate run buttons
- [x] Shots

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

Frontend Expert results and study pages

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

**2026-12-19 audit and close.** All three boxes are met on master `ddd5590c`; no unmet item, so no follow-up issue. Delivered in nine PRs: #2838 (PR1, one card per stage in plain groups), #2841 (PR2, readiness: open to-do and to-check items), #2846 / #2848 / #2851 (PR3a-c, downloads for inputs, FMECA, report, Dispatch workbook and Dynamics case files), #2852 (PR4, "Stage x of N" with elapsed time, Settings row), #2860 (PR5, run state), #2865 (37c, status bar and Run study follow a running bundle stage).

1. **Expert never shows less than Guided.**
   - Same rows, same words: `StudyChainWorkspace.test.tsx:58` (every Guided sentence, state and why-line) and `:134` (same status, Next, chip and links as the stepper). Both read `stageChain.tsx`.
   - Open to-do and to-check items: `:155` and `:181` (every open item Guided shows, once, long list capped with a toggle).
   - Real app, template project, light and dark: Guided's eight stage rows (`inputs` to `report`) are all in Expert, none missing; Expert adds Settings, Downloads and one to-check item Guided's stepper does not list (`dc37-audit-*-{light,dark}.small.png`, rig `shoot.mjs`).
   - Run on master: `npx vitest run src/components/studyChain` plus the two bundle-run tests, 5 files, 70 tests pass.
2. **No duplicate run buttons.**
   - A stage card has no run button. The header's Run study is the one run entry (`StudyChainWorkspace.tsx:36-37`), and `StudyChainWorkspace.test.tsx:119` asserts no button named `run…` in the workspace. The running card shows a text line only (`StudyChainWorkspace.test.tsx:70`).
   - Real app: eight cards, zero run, start or solve buttons, in Guided and Expert (buttons found are the openers and downloads, e.g. "Download FMECA (.xlsx)"); one "Run study" on the Expert page.
   - 37c (#2865) keeps it at one: the header pill and Run study follow a running bundle stage (`AppHeader.bundleRun.test.tsx`, `StatusBar.bundleRun.test.tsx`).
3. **Shots.** Committed, light and dark, under `.scratch/dc-template-study-chain/shots/`: `dc37-pr1-*` (workspace done, midway), `dc37-pr2-*` (readiness), `dc37-pr3a-*`, `dc37-pr3b-*`, `dc37-pr3c-*` (downloads, blocked and out of date), `dc37-pr4-*` (idle, failed), `dc37-pr5-*` (idle, running, failed, out of date), `dc37c-three-futures-running-{expert,guided}-*`, and today's real-app pair in `dc37-audit/`.

Found, not an item of this issue: on the project that owns a scenario bundle the chain reads "not started" (the futures hold the records), so neither the Guided stepper nor the Expert workspace shows there. Both views hide together, by the `started` gate in `StudyChainWorkspace.tsx:75` and `StudyChainStepper.tsx:23`, so Expert still shows nothing less than Guided. The audit rig opens a future (`<project>-future-1`) for that reason.
