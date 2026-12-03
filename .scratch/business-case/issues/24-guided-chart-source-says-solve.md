<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 24 Guided chart source lines say "Latest solve · solved"

Status: needs-triage
Model: claude-opus-5-5
Review: UX
Blocked by: none
Size: S
Source: UX 39's review of business-case 20 PR 2 (#2288), a non-blocking follow-up. The problem predates that PR and is shared by every Results chart.
Severity: minor

## Problem

Every Results chart's source line is built in `pypsa-gui/frontend/src/pages/Results.tsx` (`chartSource.line`, about line 660) as `Latest solve · <solveWords> · <window> · <period>`. Guided shows it too, for example under the investment case's Sensitivities tornado, so Guided reads "solve" and "solved". Guided copy avoids "solve" and "dispatch" (UX 34) and names the step "the optimisation".

## Fix

Give the source line Guided words, for example "Latest optimisation · finished · <window> · <period>", taken from the same word map the Guided run states use. Keep Expert's words unchanged, and add a vitest for both modes.

## Comments
