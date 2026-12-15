<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 07c The smoothing store takes the project's stored settings

Status: in-progress
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 07 (#2388), the 09 / 06b route that stores the smoothing and 06 settings
Size: S
Wave: W2
Source: split from 07 (GK A NOT OK ask (4) on #2388, 2026-12-04)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

Once 09 or 06b stores the project's smoothing settings and 06 settings, `load_smoothing_store.current_run`, `apply_schedule_gated` and `project_floors` take them as a required argument. They are compared against the run's digest, never against the run's own copy. Today `current_run` takes an optional `SmoothingSettings` and falls back to the manifest's copy, and the 06 settings come from the 06 manifest. The gated write also refuses by name while a solve is running (solver-busy), as the other gated network writes do.

## Acceptance

- A moved smoothing setting, or a moved 06 setting, read from the project reads the run stale in `current_run`, `project_floors` and `apply_schedule_gated`. Each has a test.
- No call site passes `None` for the settings. The fallback to the manifest's copy is deleted.
- `apply_schedule_gated` refuses by name while a solve is running, before taking the undo step. A test covers this.
- No apply route in 07c (GK A plan GO, Q2 (a)): `apply_schedule_gated` keeps no caller outside tests. Its route lands later with its `services/_project_write_rules.py` row, and also checks the project's own registry context (`ctx=own`).
- `apply_schedule_gated` refuses by name a project that is not the open one with its network loaded (GK A C1).

## Files

- `pypsa-gui/backend/services/solver/load_smoothing_store.py`
- `pypsa-gui/backend/routers/compare.py`
- `pypsa-gui/backend/tests/test_load_smoothing_store.py`

## Comments

06b (2026-12-15, GK B (98) ruling): 06b PR1 stores the project's settings (`services/dc_hires_settings.py`; effective settings = the stored block, else the seed-1 defaults, assumed) and the load view judges currency from them (`load_smoothing_view.current_manifest`, with the project's `commercial.timezone` and `run_unit`). `project_floors` and `apply_schedule_gated` still use the run's own copy, so after a settings save compare can feed a run the view calls stale. 07c closes that by taking `dc_hires_settings.project_settings`, the timezone and `run_unit`, and it blocks 06b PR2 (the card's edit controls).

07c plan (2026-12-15, GK A (55)): GO with changes. Q1 (a): `PyPSAService.refuse_if_study_running` with the default sentence, inside the lock before `push_undo_snapshot`; the pre-lock check is the route's job. Q2 (a): no route in 07c, acceptance line amended. C1: residency guard in the gated write. C2: keep the `CoolingPlantUnreadable` re-raise and the `(KeyError, TypeError, ValueError) -> None` guard; test malformed 06 manifests. C3: test that compare's timezone and the card's agree on currency, and that a missing commercial block gives None. C4: named mutants listed in the PR body. C5: docstrings. Non-blocking follow-up: compare's ramp may come from the request, while the view uses the server-resolved ramp; an override reads stale and fails closed.
