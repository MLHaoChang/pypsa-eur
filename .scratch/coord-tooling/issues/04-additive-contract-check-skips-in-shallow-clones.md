<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The additive-contract check skips silently in shallow clones

Status: ready-for-agent
Type: task
Review: GK B
Size: S
Source: master red 2026-12-09, filed by the revert PR

## What happened

`tests/test_assurance_returned_shapes.py::test_the_change_is_additive_against_master` compares the live contracts with BASE (e4195e82). It skips where BASE is not in the clone. CI and `scripts/coord/premerge.sh` use shallow clones, so #2469 changed `branch-loading/1` in place, passed CI, and turned master red.

## Done when

CI and `premerge.sh` fetch BASE before the test runs, or the test fails instead of skipping when `CI` is set. Do not move BASE or weaken `breaking_changes`.
