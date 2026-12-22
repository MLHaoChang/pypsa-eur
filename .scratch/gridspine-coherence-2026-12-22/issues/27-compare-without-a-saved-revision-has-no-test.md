<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 27 Comparing a saved project without a revision has no test

Status: done
Size: XS
Review: GK A
Source: mutants of #3092, 2026-12-22; GK A2 (13) asked for this issue
Evidence: CONFIRMED, the mutant survives `test_class_b_solved_capacity.py` and `test_compare_eh_study.py`
Related: 15

## What

`compare._saved_study` passes `int(meta.get("network_revision") or 0)` to `study_state.edited_since`. Without the `or 0`, a saved project whose metadata has no revision passes None, and `edited_since` then compares the study with the open project's revision. The code is right; no test holds it.

## Fix and acceptance

- [x] A saved project without `network_revision` is judged by its own record, whatever the open project's revision is; the test fails without the `or 0`

## Files

`pypsa-gui/backend/tests/test_compare_eh_study.py`

## Comments

The test is in #3092.
