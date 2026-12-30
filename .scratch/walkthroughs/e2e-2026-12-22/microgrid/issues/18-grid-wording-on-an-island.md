# An island is asked for grid data and told to run a study it ran

Status: done (#3203); merged 2026-12-24, checked against master 2026-12-30
Severity: minor
Area: microgrid (e2e walkthrough 2026-12-22)

1. Control > Grid-forming and Guided: 'Grid-connected control: run the campus study first', after that study ran; it needs a grid connection (`controlStrategyWords.ts:145`, state `not_run` in `services/control_strategy.py`).
2. Guided 3 reads 'not needed, off-grid' and then 'Missing: Fault level at the connection point'.
