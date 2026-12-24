<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# "Unsaved · last save just now" differs from the status bar's "Unsaved changes"

Status: ready-for-agent (rechecked 2026-12-22 on f11b1555: still there, by reading)
Model: claude-sonnet-5-5
Review: UX
Size: S
Source: finance-2 04 UX nit (after #2492)
Confidentiality: SAGC-1. Generic engineering only.

## What

One page says "Unsaved · last save just now" while the status bar says "Unsaved changes" for the same state. Use one wording.

## Where

Frontend: `grep -rn "last save" pypsa-gui/frontend/src`.

## Why it matters

Two phrases for one state read as two states.
