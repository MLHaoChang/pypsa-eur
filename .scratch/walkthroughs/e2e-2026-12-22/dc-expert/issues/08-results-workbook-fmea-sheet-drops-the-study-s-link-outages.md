# Results workbook FMEA sheet drops the study's link outages

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: walk (seen in the app and checked against the API)

## What happened

The FMEA tab shows site_transformer (class B) at 7.0 M EUR/yr as the top row. The workbook's FMEA sheet, exported from the same project, has 6 class A rows only and 'Highest criticality, classes A/B' 47 EUR/yr. Its class A figures also differ from the tab's (genset_new 47 against 12.5 k EUR/yr).

## Cause and suggested fix

`results_workbook/views_adequacy.py` `_fmea` builds a fresh COPT payload; the tab reads the study's rows. Not traced further.
