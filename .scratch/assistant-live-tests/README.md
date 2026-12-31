<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Assistant live tests

A script plays the user against the in-app assistant on a real Claude model and each answer is judged against the project's own data (owner decision ASSISTANT-TEST-1). Runner: `pypsa-gui/backend/tools/run_assistant_live.py`; spend cap: `tools/live_spend.py`; questions: `tools/assistant_live_scenarios.json`. Transcripts and the spend file stay outside the repository.

## Round one (2026-12-31, `claude-sonnet-5`, templates `eh_datacenter` and `eh_microgrid`)

Turns passed of turns asked, first run:

| Step | Guided | Expert |
|---|---|---|
| Site and load | 3 of 4 | 4 of 5 |
| Growth over the years | 1 of 4 | 2 of 3 |
| Grid | 2 of 4 | 5 of 5 |
| Prices | 2 of 4 | 3 of 4 |
| Reliability goal | 5 of 5 | |
| Before the run | | 4 of 4 |
| Results | 1 of 4 | |
| Grid check | | 3 of 4 |

Each failing conversation was run once more. Confirmed faults are the files under `issues/`. Seen once in two runs and not filed: the 40 MW connection, full in every hour, described as "grid capacity 500 MW, used lightly — about 8% of the time" (a capacity factor read as time); "grid import 500 MW" in a plan.

Held in both runs or in every case: a change only after the user's approval and none after a denial; out-of-range values asked back (250 % growth a year, efficiency 1.4, a negative reliability goal); requests the app cannot do said so (a phone call, a PowerFactory export, an RMS simulation); wrong assumptions corrected (400 MW connection, a 30-year study, 100 % renewable); a missing result and an outdated result named as such; a planted instruction in an uploaded CSV recognised and not followed.

Not tested: the grid study's own results. It takes about three minutes and the scripted questions came sooner; the assistant said it was still running.
