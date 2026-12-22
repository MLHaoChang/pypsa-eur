# The cost-of-islanding study wears the campus run's freshness

Status: ready-for-agent
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

`services/campus_electrical_service.py:2210`, `routers/results_displayed.py:885`. Load x1.3 then a new campus run: still 'current' with 184,124; a rerun gives 332,186. `repro/island/test_3_study.py`. ~20 lines.
