<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Study report prints the LOLE interval of the whole horizon as h/yr

Status: ready-for-agent
Severity: major
Area: E2E 1, data centre, Guided (2026-12-22)

## What happened

Report (.docx) of `eh_datacenter_staged`, Certification table: "Expected shortfall 47.43 h/yr" and "LOLE interval 606.62 - 1,101.00 h/yr". The mean lies outside its own interval: the interval covers 18 years. Divided by 18 it is 33.7 - 61.2 h/yr. A single-period project covers one year, so it does not show there.

## Cause

`_t_certification` in `services/reports/evidence.py` formats `lole_ci` with unit h/yr; `eh_review.py` names the same value `lole_ci_per_horizon`.

## Suggested fix

Divide by `horizon_years` (as the Guided tile does), or label it per horizon. Check the basis of the EUE and EUE interval rows in the same table: they carry no basis and were not verified.
