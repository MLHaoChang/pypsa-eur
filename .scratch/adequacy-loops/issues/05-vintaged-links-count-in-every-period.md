<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 05 — A split battery's charger and discharger count in full in every investment period

Status: ready-for-agent
Model tier: opus
Size: S
Blocked by: none
Gated: GK A
Likely files: pypsa-gui/backend/services/adequacy/activity.py; pypsa-gui/backend/tests/test_adequacy_activity.py
Type: task

## What

The adequacy engines give an asset built in steps (vintages) only the capacity that exists in each investment period. `activity.vintage_breakdown` looks the steps up by component class through `_CLASS_OF_COMP`, which lists `generators` and `storage_units` only. `vintage_service.SUPPORTED_COMPONENTS` also writes them for `Link`, so for a Link the steps are never found and the plain rule applies: the final size in every period.

A split battery's power is its charger and discharger Links (`split_power_by_period`). When those are built in steps, the Monte Carlo counts the last period's size from the first period on, so early periods look more reliable than they are: a false pass. It can also err the other way: the plain rule follows the parent's own life, so once the parent has retired its later steps count as 0 (a false fail). Reported to the coordinator on 2026-12-22.

Checked on master 3ec1ec89 with one asset of each class, 10 MW built in 2030 and 20 MW in 2040, and the same `vintage_results` entry: `capacity_by_period` gives the Generator `[10, 30]` and the Link `[30, 30]`. With a parent of `build_year` 2010 and lifetime 25, the Generator again gets `[10, 30]` and the Link `[30, 0]`.

The other callers of `ActivityContext(n, "links", …)` read the same rule: the grid import and the conversion links (`eh_stages.py`, `link_supply.py`), and the business case's capacity per period (`business_case/linked_outputs.py`). A fix moves them too, wherever their Links are built in steps.

## Acceptance

- A Link with a consistent breakdown gets each period's own capacity, as a Generator does. The test compares it with PyPSA's rule, as E1 in `test_adequacy_activity.py` does.
- A split battery with vintaged Links gives the same Monte Carlo result as the StorageUnit it was split from.
- Before and after for every shipped multi-period template. A changed verdict goes to the owner before the OK.
- Check whether a Store built in steps needs the same (its energy, in `mc.py`); fix it here or file it.
