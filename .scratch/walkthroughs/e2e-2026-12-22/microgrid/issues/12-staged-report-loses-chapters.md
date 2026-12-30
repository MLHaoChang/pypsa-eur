# Reports on staged projects lose capacity, dispatch and prices, with a false reason

Status: done (#3205); merged 2026-12-24, checked against master 2026-12-30
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

`services/reports/network_chapters.py:271` reads 'Optimal Capacity', staged runs have 'Optimal Capacity | 2027'. The report says nothing was read from the current solve. `repro/export/test_chap.py`. ~15 lines, plus ~60 for a staged dispatch digest.
