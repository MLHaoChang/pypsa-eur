<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 09 — A sample weighted to almost a year pays its demand charge for the modelled months only

Status: needs-triage
Found by: GK, in the review of #3315 (E1-07).

## What

The monthly demand charge is taken to twelve months only where the weights of a period add up to a year within 1 % (`lp_bindings._whole_year`). A sampled week weighted to 8,400 hours is 4 % short, so it pays for one month, and nothing in the results names it.

## Done when

- Such a sample pays its share of twelve months (8,400 of 8,760 hours: 11.5 months), or the results say that the charge covers only the modelled months.
- A project that really covers a few months keeps paying for those months only.
- Finance has chosen between the two, and a test pins the choice.
