# Concentrator workbook adds tonnes to GWh

Status: done (#3137); merged 2026-12-23, checked against master 2026-12-30
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

`services/results_workbook/overview.py:100`, `views_network.py:233`: 'Energy served' 3,679.5 GWh is 473 GWh plus 3,206 kt; system LCOE about 67 instead of 525 EUR/MWh. `repro/export/conc_units.py`. ~40 lines.
