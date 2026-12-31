# Evidence report prints the 18-year interval as h/yr

Status: done (#3205); merged 2026-12-24, checked against master 2026-12-30
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

`services/reports/evidence.py:515`: '4.73 h/yr' then '62.25 - 108.20 h/yr'. `repro/reliab/ci.py`. The screen half (process 03) is fixed on this branch. Frontier 'Shed hours (h/yr)' near line 545 looks the same: unproven. ~3 lines.
