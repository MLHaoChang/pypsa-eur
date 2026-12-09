<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 61 CCGT and SCGT candidates missing from the investment case's asset owners

Status: needs-triage
Review: GK B
Size: S
Source: follow-up from issue 03 (fuel-cell candidate), pre-existing on master 95c83b2d
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

The committable CCGT candidate (issue 02) and the simple-cycle gas turbine candidate (issue 42) add Generators to the datacenter templates but never add them to `commercial.value_flows.asset_owners`. The finance/investment case therefore leaves their capex and cash flows out. Issue 03 adds the fuel-cell candidate to `asset_owners` with the genset's owner (`_with_fuel_cell_owned` in `project_templates/eh_templates.py`); the gas-turbine candidates need the same.

## Acceptance

- With either gas-turbine candidate on, its asset id appears in `asset_owners` with the genset's owner, and the investment case's capex includes it.
- A test fails on master and passes with the fix.
