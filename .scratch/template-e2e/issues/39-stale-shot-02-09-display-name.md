<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 39 — shot 02/09-live-study-disabled-light.png predates the display-name wording

Status: done
Model: claude-haiku-5-5
Review: UX
Blocked by: none
Size: S

Open item from the template-e2e 02 stack hand-off.

## Problem

UX 27 (non-blocking): `.scratch/template-e2e/shots/02/09-live-study-disabled-light.png` shows the old wording.

## Wanted

Re-shoot it with the current display-name wording (use scripts/coord/shots.sh).

## Comments

- 2026-12-12, PR #2667: the live-study state could not be reproduced (the old shot's 50 MW import and four unconfirmed assumptions, and its live study, are not in a fresh template project). The new shot `09-connection-grid-display-names-light.small.png` shows the Guided "Connection & grid" step of the Data Center Energy Hub with the current display-name wording: the template defaults (40 MW import, six unconfirmed assumptions) and no live study run.
