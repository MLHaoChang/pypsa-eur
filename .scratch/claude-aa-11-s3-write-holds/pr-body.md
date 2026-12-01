## Changes proposed in this Pull Request

Assistant assurance issue 11, slice S3 (`.scratch/assistant-assurance/issues/11-required-guards-and-effect-verification.md`; plan GO from GK B (77), conditions in `.scratch/claude-aa-11-s3-write-holds/plan-go.md`). It builds on S2 (#2193, merged).

This extends job holds to writes (A3.6: duplicate and conflicting args, and a late worker reconciled without replay). When an untasked, non-external call of an effectful non-job tool times out in an ordinary turn, the chat holds that tool until the orphaned call ends.

- `harness/job_holds.py`: `open_on_write_timeout` opens an in-memory hold keyed (binding, tool). `check()` refuses the same args as `operation_pending` and other args as `operation_conflict`.
  - The done-callback drops the hold first, in try/finally. It takes `session._lock` itself and calls nothing while holding it (LISTENER-OUTSIDE-LOCK-1). A future already done at `add_done_callback` still clears the hold.
  - The late result is stored with the turn it landed in. It is served once, with `late_result: true`, instead of a handler run, to the first same-fingerprint call of that turn. A further call runs.
  - After the next user message an unserved record is dropped, and a one-line note says the earlier call returned a result or ended with an error (never that its effect landed), and to check the current state. The same args then run as a new operation.
- What is served:
  - a read_back or snapshot tool re-runs its adapter on the request thread;
  - an unverified tool gets `outcomes.unverified`;
  - `uncertain`/`late_result` is used only where no read can run;
  - a late exception is a `tool_result` with `error_type`, and its outcome is `uncertain`/`late_exception`, never completed and never a `tool_error`.
- `harness/loop.py`: opens the hold on a write timeout (`write_hold_scope`). Tasked calls, external calls and checked turns open none. Job tools keep their own path, and `abort_simulation` is never held.
- Fixed from mp-code-review:
  - the serve/check race;
  - a served outcome that cannot be read;
  - write-note watch release;
  - `abort_simulation` never held.

**Known gap (GK B Q1):** another chat on the same project is not held, because `session._holds` is per session. The write commit lock still serializes the writes themselves. Sessions are replica-bound, and a restart kills the orphaned worker.

**Tests:** `tests/assurance_acceptance/test_p3_write_holds.py` (27 tests, no sleeps; Event pattern). It covers:
- same args pending, other args conflict;
- a same-turn retry gets the stored result and the handler runs once;
- after a new user message the same args run again;
- a result landing during the next turn is served once in that turn, and a second call runs (GK B (77) NOT OK @fb2b8aa3, ask 1);
- one that lands in a turn and isn't asked for there is noted at the next;
- an error while publishing still clears the hold;
- a re-entrant listener (bounded acquire);
- an already-done future;
- tasked, external and job calls open no hold.

`test_only_a_message_the_person_typed_ends_the_turn` reads the source text rather than behaviour. It is brittle, and says so.

The write-hold and job-hold suites (`test_p3_write_holds.py` and the three `test_p3_job_hold*.py`) give 208 passed.

**Mutants** (`scripts/coord/mutants.py`, base c0e78093, target `test_p3_write_holds.py`; triage in `.scratch/claude-aa-11-s3-write-holds/mutants.md`):
- job_holds.py: 61 of 66 killed;
- loop.py: 19 of 24 killed.

The first run left 20 survivors; tests were added for every real one. Equivalent survivors:
- job_holds.py:437, `future.cancelled()`: `future.exception()` raises CancelledError, which `_settle` catches.
- job_holds.py:1034 (two mutants): killed by `test_p3_job_holds.py`, or a read tool finds no hold.
- job_holds.py:498 (two mutants): an unverified kind has already returned, and no WRITE_TOOLS tool has another kind.
- loop.py:3796, `args or {}` (three): args is never None here.
- loop.py:4256, `and task_ticket is None`: a tasked call is never in `write_hold_scope`.
- loop.py:3793, the `is_write_tool` conjunct: `open_on_write_timeout` and `check()` return None for a non-write tool.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked. (AI-generated: written by Claude Code.)

Session: session_01G7qCunEsgpu2EMgokzDARu

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunEsgpu2EMgokzDARu
