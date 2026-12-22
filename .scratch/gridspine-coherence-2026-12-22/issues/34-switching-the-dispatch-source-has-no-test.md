<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 34 No test covers a run that switches to another run's dispatch

Status: ready-for-agent
Size: S
Review: GK GridSpine
Source: mutants of issue 10
Evidence: CONFIRMED on 8666ab44, see below
Related: 10

## What

`begin_run` in `gridspine/drivers/freshness.py` removes the results of an earlier run when the inputs change. It keeps `dispatch.csv`, `loads.csv` and `dispatch_balance.json` only when the run's dispatch source is its own directory.

A run that switches to another run's dispatch must drop its own old tables. Otherwise, a run that fails before it copies the new ones would show the old tables as its own and offer to resume from them. The code does this today, but nothing tests it.

With `same_dir(config.from_dispatch, out)` replaced by true, all 196 tests of `test_run_freshness.py`, `test_year_study_resume.py` and `test_network_source_balance.py` pass.

## Fix and acceptance

Tests only; the code is right.

- [ ] A finished run, started again with `from_dispatch` set to another run, has none of its own three files left after `begin_run`
- [ ] When that new run fails before the copy, its status is not resumable
- [ ] Both tests fail with the mutant above

## Files

`tests/gridspine/test_run_freshness.py`, beside `test_a_run_whose_dispatch_source_is_its_own_directory_keeps_only_its_tables`
