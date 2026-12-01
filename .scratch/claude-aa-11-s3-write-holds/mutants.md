<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# S3 mutants (base c0e78093, target test_p3_write_holds.py), 2026-12-01

The first run had 20 survivors (job_holds 14/66, loop 6/24). Tests were then added
for the real ones; re-run to confirm the kills.

Real (tests added):
- job_holds:663, terminal's `if hold.write`: test_a_write_hold_ends_only_when_its_callback_has_run.
- job_holds:1037, the write branch of check: the pending test asserts the write wording.
- job_holds:479, release of the replaced record: test_a_newer_late_result_releases_the_one_it_replaces.
- job_holds:498 (the `or` mutant, and the write_note conjunct dropped): test_a_write_with_no_note_serves_uncertain.
- job_holds:497, `or uncertain`: test_an_unverified_late_failure_serves_uncertain_never_nothing.
- job_holds:549, the note wording: test_the_note_says_whether_the_late_call_ended_in_an_error.
- loop:3793, the assurance conjunct: test_a_checked_turn_opens_no_write_hold.

Equivalent or killed by another target:
- job_holds:437, `if future.cancelled()` → False. future.exception() raises CancelledError, which _settle catches, so the record is None: the same clear and release, plus one log line.
- job_holds:1034, `write or is_job_tool` → `write`, and `if False`. Job tools: test_p3_job_holds.py kills it (job holds would stop refusing). Read tools: the store paths find no hold.
- job_holds:498, `kind in (...)` dropped, and `hold.tool in WRITE_TOOLS` dropped: an unverified kind has already returned, and no WRITE_TOOLS tool has another kind.
- loop:3796, `args or {}` (three mutants): governs() reads args only for task tools, and args is never None here.
- loop:4256, `and task_ticket is None`: a governed (tasked) call is never in write_hold_scope.
- loop:3793, the second variant: check the full line on the re-run.

## Re-run (2026-12-01)

Same command, python from /root/.venv-pypsa-gui (the pixi test env is absent). Target
test_p3_write_holds.py. job_holds.py: 66 mutants, 61 killed, 5 survived (was 14).
loop.py: 24 mutants, 19 killed, 5 survived (was 6). All real survivors from the first
run are now killed. Remaining survivors, all on the equivalent list or equivalent by guard:
- job_holds.py:437 `if future.cancelled()` -> False: equivalent (listed).
- job_holds.py:1034 `if not (write or is_job_tool(tool))` -> False, and `write or is_job_tool` -> `write`: listed (killed by test_p3_job_holds.py, or read tools find no hold).
- job_holds.py:498 two mutants (`kind in (...)` dropped; `hold.tool in WRITE_TOOLS` dropped): equivalent (listed).
- loop.py:3796 `args or {}` -> `args and {}`, `{}`, `args`: equivalent (listed).
- loop.py:4256 `and task_ticket is None` dropped: equivalent (listed).
- loop.py:3793 `job_holds.is_write_tool(tool_name)` conjunct dropped (the "second variant"): not on the original list; equivalent by guard. open_on_write_timeout returns None for a non-write tool (job_holds.py:413), and check() for a non-write, non-job tool returns None at :1034, so a wider scope opens and refuses nothing extra. A job tool is already held by hold_scope.

Tests: test_p3_write_holds.py plus the three test_p3_job_hold*.py suites: 208 passed.
