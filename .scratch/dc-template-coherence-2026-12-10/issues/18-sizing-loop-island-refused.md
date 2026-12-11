<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The sizing loop refuses every project with island constraints on

Status: ready-for-agent
Type: bug
Model: Opus. Review: GK A.
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: C#02 (`02-front-island-refused.md`), filed under GK A condition F2-6.

## Problem

`services/adequacy/sizing_loop_runner.py:122` (`refusals`) refuses the loop whenever `island_constraints` is on: "their island_config.json apply is not reproduced in the loop". Both DC templates ship with island constraints on, so the sizing loop cannot run on either. The loop also solves under a private `ProjectContext(network=base)` with no `storage_dir` (`sizing_loop_runner.py:697`), the same blind context C#02 fixed for the front: the island rows, reserve products and DC curtailment terms are not read there.

## Acceptance criteria

- [ ] The loop solves against a private copy of the project's solve sidecars, as the front does since C#02 (`front_runner.FRONT_SIDECARS`, `_snapshot_sidecars`), and the island refusal line is removed.
- [ ] A test: one DC template at fixture size runs the sizing loop to a result.
- [ ] A loop result goes stale when a sidecar it read changes (as `front_runner.front_edited_since`).

## Likely files

`services/adequacy/sizing_loop_runner.py`, `services/adequacy/front_runner.py` (share the snapshot helper).
