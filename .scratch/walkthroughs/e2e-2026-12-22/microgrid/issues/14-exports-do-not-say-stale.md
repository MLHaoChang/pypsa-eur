# Investment case and network exports do not say they are out of date

Status: done (#3153, #3474); merged 2026-12-29, checked against master 2026-12-30
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

`routers/results.py:3333` (investment case xlsx, download time as 'Generated at'); `routers/io.py:78`, `:156`, `:251` pair new inputs with the old solve (CSV shown, NetCDF and Excel unproven). `repro/export/test_stale.py`, `test_native.py`. ~35 lines.
