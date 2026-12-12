<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Queue location refusal: deferred journey step and two GK notes

Status: done
Model: claude-opus-5-5
Review: GK B + UX
Blocked by: none
Size: M
Type: task
Source: te 50 hand-off (#2116) (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- The journey step for the queue location refusal was deferred; add it to the template journeys.
- GK: a refused job passes the claim. It shows as running for an instant, and `cleared_result_state` blanks in-memory results until reload.
- GK: the study-running `RuntimeError` precedes the location check, so a project with both reads `queue_error`; the order should put the location refusal first.

## Comments

- te 55 (2026-12-12): the dequeue location check in `solve_queue._run_solve_job` now runs after the context is resolved and before both the study-running check and the context claim. A refused job never sets the context `running` and never calls `cleared_result_state`; the card goes onto the context with its results kept, unless a live worker or a running study owns it. Tests: `test_a_refused_job_never_claims_the_context`, `test_the_location_refusal_comes_before_a_running_study` (`tests/test_live_runner_location_gate.py`). Journey step: `template-journeys.mjs`, "Results > Operation: Run the solve without a location ...", run before the anchor is confirmed, every template, both modes. Not changed: the job row itself still reads `running` while the project is hydrated, as every dequeued job does; the check needs the network it will solve.

