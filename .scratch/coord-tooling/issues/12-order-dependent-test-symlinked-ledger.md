<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Order-dependent test: `test_a_symlinked_ledger_is_unreadable`

Status: ready-for-agent
Review: GK B
Size: S
Source: a random-order run on #3084; fails the same way on master 05ac647b

## What

`pypsa-gui/backend/tests/test_experiments_commercial_case.py::test_a_symlinked_ledger_is_unreadable` fails when it runs alone: `advance_experiment` refuses with `no_chat_session`, not `experiment_checkpoint_unreadable`. The test sets no chat session; it passes only when an earlier test in the process has left one behind.

Reproduce, from `pypsa-gui/backend`:

    python -m pytest tests/test_experiments_commercial_case.py::test_a_symlinked_ledger_is_unreadable

## Done when

- the test sets its own chat session, as `arm()` does, and passes alone;
- the chat session a test sets does not outlive it, or the issue says why that stays.

## Comments
