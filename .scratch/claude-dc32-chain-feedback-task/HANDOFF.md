# Hand-off: DC 32 slice 2, PR #3059

Branch `claude/dc32-chain-feedback-task`. Three NOT OK verdicts stand, all at 72d6e223, all as PR comments:
security (3 asks), GK B (7), second pass (6). No OK yet.

## Done on the branch, tests pass

- Security 1: requeue of a feedback job answers 409 `chain_feedback_requeue`. It is keyed on the kind itself, so it
  works before or after #3055. #3055 renames `_CHAINED_KINDS` to `CHAINED_KINDS`: whichever PR merges second has a
  conflict in `services/solve_queue.py`; keep `KIND_CHAIN_FEEDBACK` in the tuple.
- Security 2: a lease further ahead than `LEASE_S + CLOCK_MARGIN_S` counts as expired; `feedback_store._clean` drops
  malformed parts of a log.
- Security 3: `feedback_store.public_text` strips the storage roots from rounds, verdict, attempt reason and job error.
- Security, not blocking: a huge `budget_s` or `max_rounds` is a short 422. The partial snapshot folder and the
  process-wide lock held while `start` loads the network are left as they are; say so in the PR body.
- GK 1 / second pass 1: a digest of everything `resolve_inputs` returned, compared after each round and at the
  converged end. `tests/test_chain_feedback_bound_inputs.py` runs it on the real template project (goal, X/R).
- GK 2: `FS.start(may_replace=)` with `_refuse_live`. GK 3 and (d): `begin_attempt` and `_ended` end the log and its
  attempt in one write; `_fail_attempt` is gone. GK 4: a stop after the last checks ends `aborted`.
- GK 5 / second pass 2: `run_queued` returns `RunEnd(status, error)`; the GET has `failed_job`.
- GK 6 / second pass 5: heartbeat tests (long run, lost lease, thread end).
- GK (c): another process's running log reads `checked: false` with a note.
- Second pass 4: an end that was not written gives a failed job. Tested for a converged run only.

## Left to do

1. Second pass 1: add a `poc_ramp` study-basis override to `test_chain_feedback_bound_inputs.py`. It reaches the
   digest through the ramp row, so use a request without `ramp_mw_per_min`. If the request gives the ramp, decide
   whether the basis itself belongs in the digest (the reviewer's probe expects a stop).
2. Second pass 2: a route test of `failed_job` with an earlier converged log present.
3. Second pass 3 (new, no code yet): a Save-As copy inherits the running log and attempt
   (`routers/projects.py::_carried_study_chain`). Idea, not tried: in `_gone`, for a log this process owns, compare the
   queue job's `storage_dir` with the project folder and treat a mismatch as gone; the next read or start then ends the
   copied log and its attempt.
4. Second pass 4: the same test for a `not_converged` run that loses its lease before `finish`.
5. Second pass 5, remaining heartbeat mutants: giving up on the first busy lock, and `RENEW_S` above `LEASE_S`.
6. Second pass 6: tests for `interrupt` (`when`, run id, `running`, `ended_at`), `_settle` passing `when`, the lease on
   `renew`, round saves and the `failed` end, `_run_chain_feedback_job` (parked, cancelled, no storage, chained kind),
   the boot sweep (kind, `storage_dir`, never fails the boot) and the routes (GET never waits, 409 on a busy metadata
   lock for GET and POST, 422 for `IntentInputsRefusal` and `SizingLoopRefusal`).
7. Second pass, not blocking: move the boot sweep's `try` inside its loop; retry `finish` on a busy metadata lock.
8. Mutants on the final code: `feedback_run.py` and the `feedback_store.py` diff. The first pass (252 on the old code
   against the unit file alone: 124 killed, 128 survived) is out of date, because most lines have moved. The re-run of
   the survivors was stopped at 67 killed; the only survivors it had shown were old lines 190, 193 and 684.
   Run survivors against the run, route, store and bound-inputs files, then put the list in the PR body, with a probe
   for each one called equivalent.
9. `scripts/coord/prepush.sh`, push, then message the new head to all three reviewers.

## Who

- GK: session_01G7qCujHNfcQjn5RWy92kQF. Second pass: session_01G7qCunQRf8FkshVkZpdDvw. Security:
  session_01G7qCujRMPnpDaVTQz9K2rR. They have not been told about this head, because the asks above are open.
- Merge lead for `premerge ok <sha>`: session_01G7qCuixbp3yC9TzrepRJZs.
- `claude/staged-critical-load-availability` changes `feedback_template.ram()`; this PR does not touch that file.

## Local test notes

- `test_workflow_provider_parity.py` (2 `anthropic` cases) fails the same way on master in this container.
- `test_experiment_comparison.py` failed once under load and passed 26 of 26 alone.
- `affected-tests.txt` here is from before the review fixes.
