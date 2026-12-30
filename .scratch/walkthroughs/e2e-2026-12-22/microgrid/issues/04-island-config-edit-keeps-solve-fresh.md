# Editing island settings or cuts does not make the solve out of date

Status: done (#3153); merged 2026-12-29, checked against master 2026-12-30
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

`services/workflow_tools.py:839` leaves `island_config.json` and `island_cuts.json` out of the input fingerprint, though the staged microgrid solves with island rows on. `repro/island/test_1_fingerprint.py`; `lp_effect.py`: N+3 moves the objective 50,977,134 to 52,736,940. The hash was tested, not the banner. ~15 lines.
