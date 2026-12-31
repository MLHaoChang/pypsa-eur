# Canvas: 'Run a simulation to enable' after a finished study; island loads called 'Data hall'

Status: done (#3203); merged 2026-12-24, checked against master 2026-12-30
Severity: minor
Area: microgrid (e2e walkthrough 2026-12-22)

1. `SnapshotPicker.tsx:157` needs `condition` and `solve_time`; after a Guided study `/api/simulation/status` has dispatch `fresh`, objective 3,473,806 and both null. `bess_new` shows 0 MW while 7.52 MW was sized.
2. `utils/assetTypes.ts:136` labels every electrical load 'Data hall'.
