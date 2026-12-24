<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Commercial experiment cases through a carded IC sensitivity chat tool

Status: ready-for-agent; plan GO by GK B (109) 2026-12-19 under C1–C9 below; starts after PR2 (coordinator v98 order)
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

## Plan verdict (GK B 109, 2026-12-19): GO under C1–C9

Precondition: `owner-decisions.md` does not yet record LV10 option 2. Both PR
bodies cite the coordinator v98 relay of the owner's choice (2026-12-19 22:04Z);
the coordinator lands the row.

Answers:
- (a) Fixed server steps only. The model supplies a driver key and a side, nothing numeric.
- (b) A new run-evidence kind (e.g. `ic_sensitivity_step`), not an `investment_case` section.
  - Its identity is (driver, side) with metric npv/irr.
  - It never certifies as the base case's NPV.
  - The row records the basis (absolute, not incremental) and the server's step value as literals.
- (c) Two PRs, each under 1,500 lines.
  - PR-A: the tool, the evidence and the registry fragments, with the Security review.
  - PR-B: the experiment adapter.

Conditions:
- C1. **Card binding.** The card binds the saved fingerprint, the base assumptions digest
  and the driver/side.
  - Approve re-checks all of them (`decision_guard` → revoked).
  - Queue time re-checks each guard again, under the project/job lock.
  - Tests: a change between card and approve, and a change between approve and queue.
- C2. **Single-use card.** One card queues at most one step. A replayed or duplicate
  approve queues nothing. Tested.
- C3. **No overlap with the panel.** A chat step refuses with a literal kind while the
  panel's ten-step chain (or any job) runs, and the panel refuses while a chat step
  runs. Both orders are tested.
- C4. **Isolation.** The baseline project files stay byte-identical, and the live
  `solver_state`/`_state` and the investment-case cache are untouched. Both are asserted.
- C5. **Refusal kinds.** Each refusal has its own literal kind and its own test:
  - unsaved;
  - busy;
  - stale IC;
  - campus equipment;
  - unknown driver;
  - numeric step;
  - a path outside `commercial.sensitivity`.
  A mutant per guard must kill its own test, not a neighbour's.
- C6. **No values on failure.** An aborted, stale or failed step publishes no values, with
  one test per path. Every failure path writes an outcome row after the attempt row
  (standing ruling #2925).
- C7. **Registry and parity.** Narrow `not_via_chat` to the ten-step panel chain and keep
  the entry honest. At a trial merge run:
  - route-parity, inventory and the control matrix;
  - the error-kind manifest and `ChatPanel.manifest`;
  - if a route changes: `test_route_chat_disposition`, acl, `write_surface_lock` and
    golden coverage.
- C8. **PR-B completion.** A commercial case completes only when its evidence digests
  equal the frozen preflight. Comparison/export pairs only evidence of the same kind
  and basis. Every other commercial shape keeps #2986's refusal, pinned by an
  enumerated table.
- C9. **Mutants.** Run mutants on ic_sensitivity.py's new entry, the evidence publish and
  the adapter. List the survivors in each PR.

Send each PR to GK B (session_01G7qCunUQ2f5WzT9tUYcYcD) when it opens.

## PR-B plan verdict (GK B 111, 2026-12-21): GO with option A under P1–P12

Option A: one commercial case per experiment. Two commercial cases are two experiments, compared
or failed independently; a two-case commercial plan stays in the unsupported table.

- P1. Shape table both ways: the one supported shape pinned; every other commercial shape refuses
  `experiment_domain_unsupported` at prepare and advance with nothing written (including a
  case-sensitive driver, a trailing dot, a unit, a list index).
- P2. Typed kinds are literal `error_kind` dicts in the fragment; each is tested at start and again
  at prepare for a plan changed after start.
- P3. Effect safety: the reserved attempt and `submitting` are saved before the handler; a crash
  there reads uncertain, never ready; an unreadable ledger is `experiment_checkpoint_unreadable`;
  double advance, second invoke and replay after restart are tested; a handler raise is uncertain
  and never retried.
- P4. Completion (C8): one killing tamper case per evidence check (manifest status, kind, mode,
  actor, fingerprint, availability; step key, driver, side, step, basis, base_case, base
  assumptions hash, input fingerprint; NPV finite, missing, NaN, inf); evidence changed after
  completion → `experiment_evidence_changed`.
- P5. The job is taken only when its id is the ledger's, its kind is `ic_sensitivity`, its project
  is the baseline's, and it carries the ledger's run id.
- P6. NPV/IRR come from the recorded evidence, never the handler's return or the model; the e2e
  asserts exact equality with the panel's step.
- P7. Comparison: different kind or basis → `comparison_kind_differs`; a commercial pair needs the
  same currency (`comparison_currency_differs`) and the same prepared baseline; one failed → partial.
- P8. Stale: an edit after prepare refuses advance (`experiment_preflight_required`); an edit after
  advance but before invoke → `experiment_context_changed`, nothing submitted; a guard refusal
  reads the preflight stale.
- P9. Reconcile refuses commercial with `experiment_adapter_unavailable`; uncertain never
  auto-completes (listed as skipped).
- P10. `runnable()` admits only (commercial, 1); a brief agrees for one case and refuses two.
- P11. The step writes no project input: the e2e checks only the run evidence and the experiment
  records are new.
- P12. Trial-merge run of the error-kind manifest, route disposition, write-surface lock, golden
  coverage, the experiment suites, and inventory/parity/control matrix; mutant survivors get a
  probe test.
