<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Commercial experiment cases through a carded IC sensitivity chat tool

Status: needs-triage; plan to GK B, ready-for-agent once GK B agrees it
Model: Opus
Type: task
Blocked by: 10 (PR1 #2986, the refusal this slice narrows; PR2, the reliability adapter: both edit experiments.py prepare and experiment_execution.py advance, so LV24 starts after PR2 merges)
Reviewers: GK B (harness, finance); Security (a new execution path from chat)

## Goal (owner, LV10, 2026-12-19)

Option 2, "Add a chat tool": a new carded, execution-tier chat tool over
`services/ic_sensitivity.py`, with run evidence per step, reviewed by Security.
This is how a commercial/settings experiment case runs from chat.

## Background

Issue 10's 2026-12-19 note holds the inventory. No chat tool recalculates commercial
outputs on an isolated copy today:
- the IC sensitivity runner copies the saved project and re-solves it in isolation;
- it is Results-only (`routers/results.py:3196`, and
  `services/not_via_chat.d/claude-business-case-20-sensitivities.json`);
- it writes no run evidence (`ic_sensitivity.py:17-18`).

#2986 makes every commercial plan refuse with `experiment_domain_unsupported`.

## Scope

1. **Chat tool.** Add one chat tool as a fragment pair:
   `harness/catalogue_tools/<stem>.py` + `services/chat_dispatchers/<stem>.py`.
   - Its tier is execution, and it is always carded.
   - It queues ONE `ic_sensitivity` step (one driver, one side) on the saved project.
   - It goes through the same guards as the Results route: the project is saved
     and idle, the investment case is current, no job is queued, and no campus
     equipment is in the case.
   - Its arguments are only a driver key from `services/finance/sensitivity.py:DRIVERS`
     and a side (`low`/`high`). The step size is the server's fixed step for that
     driver; the model never supplies a value or a path.
2. **Run evidence.** Each finished step publishes run evidence (`services/run_evidence.py`):
   - the step's NPV/IRR, plus the base and step assumptions digests
     (`investment_case_runner.assumptions_digest`);
   - the saved input fingerprint.
   An aborted, stale or failed step publishes no values.
3. **Experiment adapter.** Experiments `domain=commercial` accept only
   `commercial.sensitivity.<driver>` targets with `value_type: enum` and a
   `low`/`high` value. Every other commercial shape keeps #2986's refusal.
   - `prepare_experiment` binds the saved input fingerprint and the base assumptions digest.
   - `advance_experiment` offers this tool as the exact `next_call`, then the
     bounded `wait_for_job`.
   - Completion requires a terminal success and intact evidence whose digests
     match the frozen preflight.
   - The ledger, caps, no-replay and cancel/reconcile rules are those of
     `.scratch/live-voice/experiment-case-advancement.md`.
4. **Registry changes.**
   - Move the IC sensitivity entry out of `not_via_chat.d` (or narrow it to the
     ten-step chain the panel runs).
   - Add the new error kinds as a `tool-error-kinds.d` fragment.
   - Add route-parity and inventory fragments as the guards require.

## Acceptance (tests)

- A real small fixture runs one driver step from chat on an isolated copy. The
  baseline project files stay byte-identical, the result's NPV equals what the
  Results panel's step produces for the same driver and side, and run evidence
  binds the digests.
- No card means nothing is queued, and a declined card queues nothing.
- An unsaved, busy or stale baseline, or campus equipment in the case, refuses before queueing.
- An unknown driver, a free numeric step, or any path outside
  `commercial.sensitivity.<driver>` refuses with a typed kind, and
  `experiment_domain_unsupported` holds for every other commercial shape.
- Interruption: an aborted step reads not completed and publishes no values; a
  repeated advance cannot resubmit.
- A changed finance or commercial input after prepare makes the preflight stale and refuses advance.
- Partial failure: of two commercial cases, one fails and the other stays
  intact; neither reads completed without evidence.
- Comparison or export of two commercial cases uses only matching-basis evidence.
- Mutants on the changed service modules: survivors listed in the PR.

## Likely files

- New: `harness/catalogue_tools/<stem>.py`, `services/chat_dispatchers/<stem>.py`,
  `tests/test_experiments_commercial_case.py`, error-kind and route fragments.
- Changed:
  - `services/ic_sensitivity.py` (a single-step entry, plus an evidence publish);
  - `services/run_evidence.py` (a step kind);
  - `services/experiments.py` (commercial preflight);
  - `harness/experiment_execution.py` (the commercial submission and observe path);
  - `harness/job_holds.py` (#2969 merged it at a4fd5cf0; build on that);
  - `services/not_via_chat.d/claude-business-case-20-sensitivities.json`;
  - `harness/docs/recorded-runs.md`.

## Open for the plan review

- Fixed driver steps only (proposed), or a bounded typed step per driver?
- Should evidence go in a new run-evidence kind, or in a section of `investment_case`?
- Is one PR right, or two: the tool and evidence first, then the experiment adapter?
  The guide is PR-SIZE-1 (about 1,500 lines).
