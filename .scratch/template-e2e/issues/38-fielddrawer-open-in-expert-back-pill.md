<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 38 — FieldDrawer "Open in Expert" has no Back pill

Status: done
Model: claude-sonnet-5-5
Review: UX
Blocked by: none
Size: S

Open item from the template-e2e 02 stack hand-off.

## Problem

UX 2 (non-blocking): after Open in Expert from the FieldDrawer there is no Back pill to return to Guided.

## Wanted

Add the Back pill, matching other Guided-to-Expert hops.

## Outcome
Already working on master: the drawer hop sets the Back pill and it survives the cold Expert view; a regression test now pins it.
