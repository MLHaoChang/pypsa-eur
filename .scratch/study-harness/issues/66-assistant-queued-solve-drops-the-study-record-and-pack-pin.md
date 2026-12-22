<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 66 — An assistant run's queued solve drops the hub study record, an unsaved pack pin and the common-cause groups

Status: done (#3090)
Type: task
Gated: the app gatekeeper (plan first)
Likely files: pypsa-gui/backend/services/solve_queue.py (`_apply_capture`); pypsa-gui/backend/services/solve_capture.py (`sidecars`); pypsa-gui/backend/tests/test_harness_immutable_solve.py

## What

Found by the app gatekeeper on #3058 48c53f14. All three reproduce on master 3ec1ec89; #3058 changes neither `_apply_capture` nor `sidecars`.

The captured solve runs on a private context hydrated from the capture folder. `_apply_capture` saves that context into the project, so what only the project's own context held is lost:

1. The finished Energy Hub study record: `eh_study_record` in `results_state.pkl` is None after the solve, while the open project still shows the study. A restart or an eviction loses it.
2. A market pack pin applied but not yet saved: no pin file is written, and the pending pin is gone from the open project.
3. `adequacy_common_cause.json` is not among the captured files, so a contingency rule with common-cause groups does not find them (`services/solver/contingency_dispatch.py`). Shown: the file is not in the capture. Not shown: a solve that fails for it.

Found while it was fixed (#3090):

- Point 3 is a refusal, never a silent wrong result: a contingency rule that uses the groups is refused with "no common cause group named ...".
- 4\. A finance or business-case edit made before the job finished was lost: the job's older settings replaced it.
- 5\. On a project nobody has open, for example after a restart, the result of a solve with a contingency rule was always discarded, as if the inputs had changed.

An ordinary queued solve keeps 1 and 2.

## Reproduce

In `tests/test_harness_immutable_solve.py`, before `_enqueued(eh, site)`: put a finished record in `ctx().solver_state["eh_study"]`, a pending pin for the project's folder in `solver_state["pending_market_pack"]`, and write `adequacy_common_cause.json` in the project folder. Resume the queue, wait for the job (`applied` is True), then read `results_state.pkl`, the pending pin and the job's `capture["files"]`.

## Answer

#3090 fixes all five. Its description lists each condition with its code and test. Left for later: issues 67, 68 and 69.

## Proposed fix (as first written; #3090 differs)

- In `_apply_capture`, under the locks it already holds and after `unchanged` passed, copy a finished `eh_study` from `probe` to `solved` before `_save_context`. A running study is not copied: a save is refused while one runs.
- The pin cannot travel the same way: `_save_context` ignores a pending pin when it is given `solver_config_override`, as here. Keep the pin aside and put it back on the resident context after its re-hydrate, still pending, or flush it to the project folder explicitly after the save. The plan picks one.
- Add the common-cause file to `solve_capture.sidecars()`. Ask whether `adequacy_maintenance.json` belongs there too: check whether a solve reads it.
