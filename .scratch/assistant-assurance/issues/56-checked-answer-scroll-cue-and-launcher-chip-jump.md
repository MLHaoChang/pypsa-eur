<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A long checked answer scrolls with no cue; the launcher chip jumps on hover

Status: needs-triage
Review: UX
Size: S
Source: AA 38 backlog (coordinator)
Confidentiality: SAGC-1. Generic engineering only.

## What

Two UI nits in the assistant panel:
- A long checked answer scrolls inside its box with no cue (no fade or shadow) that more is below.
- The launcher chip moves about 120 px when hovered.

## Where

Chat panel answer card and launcher chip, `pypsa-gui/frontend/src/components/`.

## Why it matters

Users miss the end of a checked answer; the moving chip is hard to click.
