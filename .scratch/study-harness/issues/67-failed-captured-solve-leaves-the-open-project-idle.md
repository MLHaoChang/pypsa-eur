<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 67 — After a failed assistant run's queued solve the open project reads idle, with no failure

Status: needs-triage
Type: task
Likely files: pypsa-gui/backend/services/solve_queue.py (`_apply_capture`)

The captured solve runs on a private context, so the open project's own state never learns that it failed: it stays `idle` with no `last_failure`. After an ordinary queued solve it reads `failed`. The job row says it either way. Reproduced by the app gatekeeper at #3058's head 48c53f14 while reviewing the plan of issue 66; not reproduced again here.
