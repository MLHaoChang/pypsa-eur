# Workbook Opex without the tariff, yearly sums called horizon, MATPOWER without load

Status: done (#3205, #3162, #3191, #3488); merged 2026-12-29, checked against master 2026-12-30
Severity: minor
Area: microgrid (e2e walkthrough 2026-12-22)

1. `overview.py:192`: Opex leaves out the 22.53 M EUR tariff on `eh_site`, and the note denies a lost cost.
2. `views_network.py:258-287`, `:353`: 'horizon' is three single years, 202,781 against about 1,289,900 MWh.
3. `routers/io.py:269`: MATPOWER has zero load, no built sizes, no branches (`repro/export/mat.py`). Refuse or warn (~10 lines).
