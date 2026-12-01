<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Focus drops when the assistant opens Results with the dock unpinned

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: UX
Blocked by: none
Size: S
Type: bug

## Problem

When the assistant opens a Results tab, focus goes back to the chat input at the end of the turn (A5.5). With the dock unpinned, the dock steps aside over Results (owner decision Q5a), and its input goes with it. The focus then has nowhere to land, so it falls to the page body. A keyboard or screen-reader user loses their place.

Nothing tests this or fixes it. The S5 browser journey (`pypsa-gui/frontend/scripts/smoke-result-navigation.mjs`) pins the dock open, so it covers only the pinned case.

## Found in

Assistant-assurance 06 S5 (#2050), raised by UX 31.

## Acceptance

- With the dock unpinned, after the assistant opens a Results tab, focus lands on the active Results tab button, or on `#main-content` when that button is not rendered (UX ruling below).
- A browser test covers the unpinned case alongside the pinned one.

## UX ruling

UX 31 (on #2050): when the dock steps aside, focus goes to the active Results tab button, the one with `aria-current`. If that button isn't rendered, focus falls back to `#main-content`.
