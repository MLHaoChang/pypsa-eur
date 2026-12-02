<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# AA 39 (b) write gate: plan GO from GK B (79), 2026-12-02 10:44Z (session note; drop before the PR)

Stacked on claude/aa-39a-exports-take-lock (PR #2248).

Gate in new `harness/write_gate.py`, only for `outcomes.ROW_WRITE_TOOLS`, wraps the handler INSIDE the
`_TOOL_EXECUTOR` worker (loop.py:4207 run_in_worker → guarded_handler :4199 → invoke_handler :4115).
Order: resolve ctx once → mutation_lock → write_epoch.begin() → try: size check, backup, before-state,
handler, diff (`changed_paths` + `_allowed`, outcomes :823/:850), restore on extra or raise →
finally: end(), release. Verdict feeds classify_write (outcomes :603, extra at :678-686).

GK B conditions:
1. One ctx: if active ctx changed between resolve and acquire, refuse; test a switch leaves both unchanged.
2. try opens right after begin(); backup raising (MemoryError) leaves epoch even, network unchanged, lock released.
3. Restore identity: justify swap vs undo_service snapshot (reuse if it fits); if swapping go through the
   set_network carry path / fingerprint & id(n) caches / solver_state; audit vars(ctx) for fields a row
   write touches, back up each; per-tool test: fingerprint of every ctx field equal after rollback.
4. Undo pop by identity (token), never "last"; test two writes in one turn, 2nd denied, 1st entry survives.
   (dirty mark_dirty loop.py:4046, bump_revision :4059/_bump_inputs_after :4062, undo push :4067 → loop :3039,
   network_undo.py:30 — all BEFORE the handler.)
5. Epoch owner thread: ctx_read on the owner refuses network_busy at once; mutant drops owner check,
   killed by a test where a handler on the gate thread reaches ctx_read.
6. Late path verdict follows LATE-RESULT-TURN-1 (stamped with the turn it lands in; never "landed" on handler word).
   (late: loop.py:4336-4340 _late_write_reader → assistant_tasks.read_late_write :2100; _WORKERS :22/:2064-2097)
7. Keep `paths_extra`, `reason: "extra_edits"`; status `denied`. `unstaged_size_cap` reason field only.
8. Send measured size numbers (baseline/mid/largest, time + peak memory, backup+restore) and the chosen cap
   to GK B before setting it; test with cap patched low.
9. Revision + input generation stay bumped on rollback (cache invalidation only): say so in PR body.
10. effects.execute out of scope: follow-up issue file under .scratch/ (Status: needs-triage). PR-SIZE-1
    ~1,500 lines excl. fixtures; split and name slices if over.
11. Mutants listed in body: drop end() from finally; drop restore on raise; drop restore on extra;
    drop meta/attr restore; drop dirty restore; pop last undo entry instead of this call's.

Backup facts: workflow_tools._network_copy :999-1006 (n.copy or deepcopy w/ _model); custom attrs
_snapshots_data, _ic_link_limits, _objective, _objective_constant, _pypsa_gui_objective_scale, _model.
user_ts stores ctx.user_ts/user_ts_meta (project_context); _serialize_user_ts :412, _restore_user_ts :490.
Tests to extend: tests/assurance_acceptance/test_p3_raise_and_extra.py, test_p3_late_write_reconcile.py,
test_p3_denied_words.py.

## Size measurements (sent to GK B (79) 2026-12-02, awaiting its word on the cap)

Linear, about 4.4 ns and 8 bytes per cell, plus 4 ms fixed. Bundled networks are tiny: the baseline has 744 cells and `tests/fixtures/pre_u2_fork/fork` 8,985, each 0.005 s. Synthetic points: 4.4e6 cells take 0.02 s and 36 MB; 1.77e7 cells take 0.078 s and 143 MB.
Proposed cap: `write_gate.MAX_BACKUP_CELLS = 1.5e7`, about 120 MB and 25% of `undo_service.MAX_BYTES`. Still to measure: a solved network with `_model`.

## Undo facts for condition 4

- The turn undo snapshot is pushed once per turn: `loop._snapshot_for_turn_undo` → `network_undo.push_undo_snapshot` (netcdf + user_ts, under `get_lock`) → `undo_service.push`, which appends `(payload, size)`. `session._undo_snapshotted` tracks the push.
- Entries have no id. `peek_entry()` gives the payload sha256, which can serve as an identity token if `push` returns it. Otherwise add a token to the entry.
- Why not restore through undo: it is per turn (state before the turn's FIRST write, not this call), and a netcdf round trip drops `n.meta`/custom attributes and costs a full export. That is the answer to condition 3.

## Cap: GK B (79) GO at 1.5e7 cells (10:45Z)

The PR body carries three things:
- the table;
- a solved-network point with a live `_model` (time and peak MB). If it is well off the line, either the cap counts it or the size check handles the solved case; say which;
- a many-dynamic-frames point (a few p_max_pu/p_set series on the 500-bus case).

Pin the cap with a test that reads `undo_service.MAX_BYTES`, e.g. `MAX_BACKUP_CELLS * 8 <= MAX_BYTES * 0.25`, or a named ratio constant.
Measurement script: the previous session's scratchpad m.py (not durable). Re-create it from the method in the table above.
