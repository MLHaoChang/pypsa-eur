<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Docked companion card off-screen for a long checked answer

Status: done
Model: claude-sonnet-5-5
Review: UX
Blocked by: none
Size: M
Type: task
Source: AA 28 (2) hand-off (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- The docked companion card goes off-screen for a long checked answer (320 px and 1280 px, `/1` too).
- `smoke-checked-answers.mjs` times out locally at `page.goto` (cold Vite).

## Comments
- Done (AA 38): the launcher popover is capped to its rail and scrolls (a hover reveals the extras and made a tall card rise above the rail); the card's max width matches the popover. The smoke script retries `page.goto` (4 attempts, 30 s each), clicks the chip first, and checks a long answer at 320 and 1280 px. Shots: `.scratch/assistant-assurance/shots/aa38-*.small.png`.
