# The lever table goes after an unedited solve; the duration lever misstates its cost

Status: done (#3137); merged 2026-12-23, checked against master 2026-12-30
Severity: minor
Area: microgrid (e2e walkthrough 2026-12-22)

`routers/results.py:4372` answers 204 after a solve although the kept report holds the levers (`repro/reliab/test_fresh.py`; UI effect by code reading). `services/adequacy/levers.py:291-297` says `energy_costed False` while the LP costs the hours (`lever2.py`).
