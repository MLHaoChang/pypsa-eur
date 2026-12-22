<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-09 — A battery of 0.00000000000001 MW buys a 343,600 EUR switchgear bay

Status: needs-triage
Rank: A
Area: E6

## What is wrong

The campus draft leaves out an asset built at exactly 0 MW (`p <= 0`). A solver often returns a tiny positive number instead of 0. Such an asset is drafted, listed in the schedule as equipment, and given a bay. The bay is bought and reaches the investment case.

## Reproduction

Runs: `repro/e6/e6_p2_runs.py <out>` first (one campus study per template), with `PYTHONPATH` = `pypsa-gui/backend` and the repo root. Then `repro/e6/e6_09_10_11_schedule.py <out>`.

Staged hydrogen hub, `bess_new_2030`, solved at 1.4e-14 MW:

| Figure at the 110 kV bus | Engine | Right |
|---|---|---|
| Bays | 11 | 10 |
| Switchgear, schedule and investment case, EUR | 3,779,600 | 3,436,000 |

Hand count: 1 transformer + 9 real units. Second route: the same study without the tiny battery buys 10 bays for 3,436,000 EUR. Which asset gets the tiny number depends on the solver, so the cost can differ between two equal solves.

## Who sees it

Equipment schedule (row "Battery storage, 0 MVA", bays, total), campus investment, investment case.

## Line at fault

`gridspine/producers/campus.py`: the `p <= 0` tests for links, generators and storage units (`draft_campus`).

## Fix

Treat a size below a stated tolerance (1 kW proposed) as not built and list it in `skipped`, as at 0 MW.

## Test

The staged hub with a storage unit at 1e-14 MW gives the same campus file as at 0 MW. It fails today, so it stays out of the suite.
