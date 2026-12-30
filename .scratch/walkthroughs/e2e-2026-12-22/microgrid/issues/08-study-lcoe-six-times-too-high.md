# Staged projects: the study LCOE is about 6 times too high

Status: done (#3249); merged 2026-12-24, checked against master 2026-12-30
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

`services/adequacy/eh_report.py:406-430`. Cost over 18 years, energy of one year per stage. `eh_site` 379.56 against 56.77 EUR/MWh; staged microgrid energy 195,308 against 1,240,134 MWh. It also counts non-electrical loads. Shown in the Expert design panel and the evidence report. `repro/reliab/lcoe.py`. ~3 lines plus the load filter.
