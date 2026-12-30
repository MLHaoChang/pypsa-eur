<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 66 — An assistant run's queued solve drops the hub study record, an unsaved pack pin and the common-cause groups

Status: done (#3090); merged 2026-12-24, checked against master 2026-12-30
Type: task
Gated: the app gatekeeper (plan first)
Likely files: pypsa-gui/backend/services/solve_queue.py (`_apply_capture`); pypsa-gui/backend/services/solve_capture.py (`sidecars`); pypsa-gui/backend/tests/test_harness_immutable_solve.py

## What

Found by the app gatekeeper on #3058 48c53f14. All three reproduce on master 3ec1ec89; #3058 changes neither `_apply_capture` nor `sidecars`.

The captured solve runs on a private context hydrated from the capture folder. `_apply_capture` saves that context into the project, so what only the project's own context held is lost:

1. The finished Energy Hub study record: `eh_study_record` in `results_state.pkl` is None after the solve, while the open project still shows the study. A restart or an eviction loses it.
2. A market pack pin applied but not yet saved: no pin file is written, and the pending pin is gone from the open project.
3. `adequacy_common_cause.json` is not among the captured files, so a contingency rule with common-cause groups does not find them (`services/solver/contingency_dispatch.py`). Shown: the file is not in the capture. Not shown: a solve that fails for it.

An ordinary queued solve keeps 1 and 2.

## Reproduce

In `tests/test_harness_immutable_solve.py`, before `_enqueued(eh, site)`: put a finished record in `ctx().solver_state["eh_study"]`, a pending pin for the project's folder in `solver_state["pending_market_pack"]`, and write `adequacy_common_cause.json` in the project folder. Resume the queue, wait for the job (`applied` is True), then read `results_state.pkl`, the pending pin and the job's `capture["files"]`.

## Proposed fix (no gatekeeper has seen it)

- In `_apply_capture`, under the locks it already holds and after `unchanged` passed, copy a finished `eh_study` from `probe` to `solved` before `_save_context`. A running study is not copied: a save is refused while one runs.
- The pin cannot travel the same way: `_save_context` ignores a pending pin when it is given `solver_config_override`, as here. Keep the pin aside and put it back on the resident context after its re-hydrate, still pending, or flush it to the project folder explicitly after the save. The plan picks one.
- Add the common-cause file to `solve_capture.sidecars()`. Ask whether `adequacy_maintenance.json` belongs there too: check whether a solve reads it.
