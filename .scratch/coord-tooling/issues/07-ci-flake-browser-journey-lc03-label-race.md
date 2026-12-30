<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# CI flake: browser journey lc03 label race

Status: needs-triage; not confirmed (checked 2026-12-30): A browser test that failed by chance on a label has no identifiable fix.
Review: GK B
Size: S
Source: coordinator backlog (CI flake)
Confidentiality: SAGC-1. Generic engineering only.

## What

The browser journey `lc03` fails intermittently on a label that is read before it renders.

## Where

See `.scratch/live-copilot/issues/03-results-and-navigation.md` for the journey. Add the failing run link when next seen.

## Why it matters

A flake costs a ~2 h GUI backend rerun per PR.

Fix by waiting on the label (expect/poll), not by a sleep.
