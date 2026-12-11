<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 12 — The study's network revision is read under a separate lock hold from its copy

Status: done
Model: claude-opus-5-5
Review: GK B
Blocked by: none
Size: S
Owner: unassigned (GK B non-blocking note on #1645; predates it)
Gated: GK B
Likely files: pypsa-gui/backend/services/adequacy/eh_study_runner.py (~l.458, `network_revision` capture); pypsa-gui/backend/services/adequacy/eh_study.py (~l.1205, the copy)
Journey fit: run → results (the "edited since" marker).

## Problem

`network_revision` is captured under one acquisition of the network lock, and the study's private copy is made under another. An edit that lands between the two is in the copy but not in the revision. The result can then read "edited since" when it is not, or miss an edit that is in the copy.

## Acceptance

- The revision and the copy are taken in one lock hold, and a test pins it (an edit between the two must not split them).

## Done (2026-12-11, branch claude/te-12-revision-one-lock-hold)

- `run_eh_study` takes an `on_copy_locked(live)` hook, called inside the hold of the project lock that makes the private copy. The runner's hook (`take_revision`) captures `network_revision` there and, for an import cap, re-checks the cap against the live network, failing the study with the existing sentence when it changed. The store is cleared only after that hold, so a refusal leaves it as it was.
- The worker's early capture and stale-cap check stay as they were (a record whose study stops before its copy still carries a revision; a stale cap fails before the store is touched).
- Tests: `pypsa-gui/backend/tests/test_eh_study_revision_one_hold.py` (an edit between the old two holds; a cap made stale just before the copy's hold).
