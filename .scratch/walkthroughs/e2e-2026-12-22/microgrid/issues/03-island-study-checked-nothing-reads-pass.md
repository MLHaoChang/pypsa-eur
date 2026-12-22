# An island study that skipped its checks reads as a pass

Status: ready-for-agent
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

`services/adequacy/grid_readiness.py:2446`, `services/campus_island_report.py:142`, `frontend/src/pages/hubDesign/ControlChapter.tsx:109`. With every size fixed the island rows are skipped, status stays `ok` and nobody reads `facts.skipped`. `repro/island/test_6_survival.py`: readiness `pass`, survival check of the same plan `infeasible`; Guided says 'EUR 0, no island limit was reached'. ~15 lines.
