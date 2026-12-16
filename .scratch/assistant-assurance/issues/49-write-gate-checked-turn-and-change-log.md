<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Write gate: the checked-turn path and the change log

Status: done
Model: Opus
Review: GK B
Blocked by: AA 39 (b) (`harness/write_gate.py`)
Size: M
Type: task
Source: AA 39 (b), GK B (79) plan GO condition 10

## What is left

AA 39 (b) gates the four row-write tools (`outcomes.ROW_WRITE_TOOLS`) in ordinary turns. It defers a delete's site footprint purge to the commit, so the footprint is not lost on a rollback. Two things stay outside the gate:

1. **The checked-turn path.** `update_component` in a checked turn runs through `harness.effects.execute` (`harness/loop.py`, `invoke_handler`), which has its own strict contract and no backup/restore. Decide whether that path needs the gate too, or whether its pre-effect contract already makes an extra edit impossible.
2. **The change log.** `change_log_service.log` records the handler's change before the gate decides. A rolled-back call leaves that entry in place, and it reads as applied ("Deleted load 'L1'"). The options are a compensating "undone" entry, or logging only after the commit.

GK B's review of #2256 (OK @c3d61f2d) named three more, none blocking:

3. **Project switch after the first `get_network()`.** `activate_context` takes only `_registry_lock`, so the gate's same-ctx check covers the window only up to the handler's first `get_network()`. No chat path switches projects mid-handler today, because later writes block on `get_lock()`, but nothing enforces it. Options: have the handler resolve through the gate's ctx, or re-assert the ctx before the commit.
4. **`chat_state` is not fingerprinted.** The per-tool rollback test does not compare `chat_state`. No row-write handler writes it today.
5. **Undo flag race on the late path.** `_drop_undo_step` sets `session._undo_snapshotted` from the worker thread, which can race the dispatch thread on the late path. The worst case is one extra undo push.

## Comments

- Coordinator triage (from the AA 39 session): Size M, Opus, GK B, plan first, two PRs.
  PR 1: the change log (item 2) defers its entry to the gate's commit inside
  `change_log_service.log` (immediate when no gate is active); the gate pins the
  handler to its ctx and re-checks the active ctx before the commit (item 3);
  `chat_state` joins the rollback fingerprint (item 4); the undo-flag race (item 5)
  is fixed under a per-session undo lock. PR 2: the checked-turn
  `update_component` path (item 1, `harness/effects.py` `execute`,
  `harness/loop.py` `invoke_handler`).
- PR 2 (item 1): an extra edit was not refused by the strict contract alone.
  `effects.execute` compared only the input fingerprint afterwards: an extra
  input cell read `uncertain` with both cells left changed, and an extra
  `n.meta` key read `completed`. The loop now wraps the checked
  `update_component` in `write_gate.wrap` with `effects.note_for_gate` (strict:
  an unreadable diff rolls back), and `execute` records `failed`
  (`rolled_back_extra_edits`) and refuses; a call with no gate note for its
  context is refused before the handler. Over the backup cap (about 1,700
  full-year series columns) the write runs unstaged and only the fingerprint
  judges it (GK B (99) condition 2), a gap the module note names with the paths
  the diff does not see (`n.name`, custom `_*` attributes, context fields). GK B's PR 1 follow-ups: the change-log timestamp is taken
  in the deferred append, and the project re-check runs just before the commit.
  Tests: `tests/assurance_acceptance/test_p3_write_gate_checked_turn.py`, two
  more in `test_p3_write_gate_log_switch.py`. Left: the UI has no words for
  `project_switched_mid_write`; an entry logged off the gate's thread is written
  at once.
