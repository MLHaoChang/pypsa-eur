<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Upload EMT results: UI per PSS/E bundle

Status: done
Model: claude-sonnet-5-5
Review: UX + GK A
Blocked by: none
Size: M
Type: task
Source: GC-22 (2) hand-off (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- Per-bundle upload UI. UX 32 rules: counts read "2 pass · 1 fail · 3 not judged", the not-judged reason is visible, the chip key is visible.

## Comments

- Done on `claude/gc-30-emt-results-upload`: `pages/CampusEmtResults.tsx` (per-bundle "Upload EMT results" and "Judge again", count line, chip key, reasons, fixed refusal sentences) inside `CampusPsseSection`; API methods in `api/campusElectrical.ts`. No backend change. Shots: `.scratch/grid-compliance/shots/gc30/`. The backend keeps one judgment per run, so only the bundle it names shows it.
