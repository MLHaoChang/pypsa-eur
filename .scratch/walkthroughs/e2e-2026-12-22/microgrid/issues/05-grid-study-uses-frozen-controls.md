# Grid study ignores control edits made after the campus draft, even on a rerun

Status: done (#3167); merged 2026-12-24, checked against master 2026-12-30
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

`services/campus_electrical_service.py:1402`, `:2599`. Droop 2 to 8 % and RoCoF 2 to 0.5 Hz/s in the sidecar: the run still reads current and a rerun still judges the old values. `repro/island/test_2_campus_fresh.py`. ~25 lines.
