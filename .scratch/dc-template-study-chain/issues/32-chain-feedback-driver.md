<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 32 Chain feedback driver

Status: ready-for-agent; partly done (#3030, #3059), checked 2026-12-30; left: No screen or chat tool starts or watches the feedback loop, so its round count, elapsed time and cost-drop flag are not visible, and outside cuts cannot be passed to a run.
Model: claude-opus-5-5
Model tier: opus
Review: GK A + GK B
Blocked by: 01, 17, 25
Size: L
Wave: W3
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The outer loop: plan, RAM check, dispatch check, then cuts and re-plan until settled or the budget ends. It runs as one durable task with stage x of N and elapsed time (TE2E-17-RUN-1), writes every round into the stage records, and accepts external cuts (29).

## Acceptance

- It converges on the template within the budget
- A cost drop between rounds is flagged
- A stopped run keeps the finished rounds

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/study_chain/feedback.py`, `sizing_loop.py`, `harness` durable tasks

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

**2026-12-18 audit (still open).** No PR yet. Missing: `services/study_chain/feedback.py` (plan, RAM and dispatch outer loop), the cost-drop flag between rounds, keeping finished rounds on a stopped run, convergence on the template, per-round stage records.

## Comments

**2026-12-21 · Plan GO, GK A (64), PR1 engine + round persistence (verbatim).**

> GK A (64): DC 32 PR1 (engine + round persistence) plan GO with F1–F12. Record this GO and F1–F12 verbatim under ## Comments in .scratch/dc-template-study-chain/issues/32-chain-feedback-driver.md before review. The PR2 durable side is GK B's call. My conditions on PR2's engine contact are F6 and F12.
>
> F1 (cut carry-over): the outer cut set carries the inner loop's final `cuts` from round k into round k+1 as well as the checks' cuts (merge_cuts; never loosened). Otherwise round k+1 re-derives them from scratch and convergence can read a cut as "added" twice. Test: an inner cut from round 1 is in round 2's cuts_in, and a check proposing a looser value leaves it.
> F2 (inner status): a round whose inner run_sizing ends not_converged, unresolved, failed or aborted is never treated as a settled plan. failed → outer failed; aborted → outer aborted; not_converged or unresolved → the outer can't read converged (its verdict names the inner status). Pin the plan status → outer status mapping with a test per inner status.
> F3 (converged means judged): a round converges only when every check ran and returned ok with no added cut. A check that is skipped, or whose rows read not_evaluated (e.g. torsional, a RAM rule without data), blocks "converged": that round reads not_converged with the skipped check and its reason named, never a silent pass (GK A (59) 6, GK A (64) 2).
> F4 (external rows): every external row is validated up front. An unknown key, a wrong direction, a non-finite value, a missing or blank `source`, or a non-mapping row each go to `refused` with a named reason; none raises, and none is dropped (GK A (61) 2). Accepted rows seed round 1 and keep their source string in provenance through every later round. One test per refusal.
> F5 (firm floor and derates): the firm floor merges by max. Derates are keyed by target and merge by the tighter value, with "tighter" defined per target. An unknown derate target is refused by name. Each derate and firm value keeps its own source; when two sources give the same value, the earlier one stays.
> F6 (initial_cuts): run_sizing_loop(initial_cuts=None) and initial_cuts={} are byte-identical to master's: compare the whole result dict against master's own output on a fixed fake solve, as a literal or a hash computed on master (GK A (32) W1), not the same code with None. Seeding goes through merge_cuts, so an unknown or non-finite seed raises the module's error. A key that appears only when seeded is new on round rows only when seeded (GK A (63) T9 pattern). If run_sizing's result is stored or reused anywhere, the seeds enter that identity when non-empty.
> F7 (cost basis): the cost-drop flag compares one defined cost: name it (the inner loop's `final` row cost_eur, the full-year row when final_solve ran) and use the same field for every round. Test the threshold at 1 − 1e-6 on both sides. The flag is a warning plus row.cost_drop, never a failure, and it never appears on a row without a drop.
> F8 (budget and stop): max_rounds above 8, or below 1, is refused by name, not clamped silently. budget_s must be finite and > 0, or None. stop_event goes into the inner run_sizing too, so a long inner solve stops, and an aborted inner reads outer aborted with every finished round. The round in flight is never passed to on_round.
> F9 (inputs unchanged): the adapter solves copies only. A test checks that the project network (object identity and its revision/fingerprint) and every sidecar the plan reads are unchanged after a full run. The RAM check reads n_fixed, a copy with the planned capacities fixed, and never the project network.
> F10 (RAM determinism and assumptions): the RAM check uses a fixed seed passed in, so two runs on the same inputs give the same rounds (test). A firm floor or derate that rests on an assumed parameter carries "(assumed <param>)" in its source (GK A (63) 2).
> F11 (on_round): on_round's failure (OSError or a meta write refusal) stops the run as failed with a named reason; finished rounds already written stay written, and a round is never reported as persisted when it wasn't. record_stage uses the existing stage-record contract (its digests and identities), not a parallel one, and the record's constraints_out lists each cut with its source.
> F12 (template and tests): the template test (build_eh_datacenter) converges within 4 rounds with cost non-decreasing and no cost_drop. The PR body gives the round table and states that existing sizing-loop results are unchanged, with a before/after line per template (MONEY-YR-SEED-1). Run mutants.py on feedback.py, plus hand mutants on: never-loosen (each direction), the convergence predicate (F3), the refusal branches (F4), the cost-drop threshold, the round and clock budget, the stop checks (before plan, between checks), and the initial_cuts seed. Show each killed or argue it equivalent against every entry point (GK A (63) 1). SAGC-1: template and generic engineering only. One release-note fragment.
>
> Send me the PR head when it's up.

**2026-12-21 · Plan GO, GK B (110), PR1 persistence + PR2 durable task (verbatim).**

> GK B (110): plan GO for DC 32, my part (PR1 persistence, PR2 durable task), under F1–F10. Record them in the issue file's ## Comments. GK A rules on the engine.
>
> PR1 persistence:
> F1. Lock and identity. `on_round` does its read-modify-write of `study_chain_feedback` inside the project-meta lock, with the read inside it too (GK B3 (6)). It writes only while its run_id is the current one and its job still holds the lease (#1088).
> - Test: a second run started after a takeover; the old worker's late round writes nothing.
> F2. Inert. The meta key and the round `record_stage` rows move neither `_network_input_fingerprint`, the network revision, nor the IC digest or staleness. Pin test.
> F3. Readers of record_stage. List every existing reader of planning, ram and dispatch stage records: chain status, staleness, gates, the report. A `feedback#<run>/r<k>` artefact must never read as that stage's current result for a normal run, unless you state why it should. Test each reader that could pick it up.
> F4. Nothing in flight is written. Test: a raise and a stop mid-round leave the finished rounds and no row for the round in flight. The meta status reads stopped, failed or interrupted, never done.
>
> PR2 durable task:
> F5. Isolation. The loop solves a private copy under `PyPSAService.solving_context(<private ctx>)` around transforms, solve and restore (#992). The live network, `solver_state`/`_state` and the IC cache stay untouched, asserted. The saved project files change only under the feedback key and the stage records.
> F6. Bound inputs. The run records the fingerprint at start. An edit mid-run stops it at the next round boundary with its own status, finished rounds kept and marked as from the earlier inputs. Test with an edit landing between rounds.
> F7. Admission. Start refuses with literal kinds:
> - another solve or queued job for the project (enqueue_unique, plus the run-time re-check under the lock where the solve happens, #1454);
> - a running #3008 sensitivity step or panel chain, in both orders;
> - an unsaved project;
> - a viewer.
> The start, status and abort routes get viewer-role rows, plus `test_route_chat_disposition`, acl, `write_surface_lock` and golden coverage at the trial merge.
> F8. Settle. The restart settle honours the replica pin and lease (#1058). The wall-clock `budget_s` is checked at stated points and settles with its own status. Abort and stop settle the job and the stage attempts on every path, raise included, with a test per path (#2925).
> F9. Convergence. "All checks ok" counts only checks that compared something; a round with zero evaluated checks never converges (#1409). Report the solve count as rounds × stages solved, matching what ran.
> F10. Mutants on the persistence writer, the admission guards and the settle paths, with survivors listed in each PR.
>
> A carded chat tool to start the run goes in PR3, after #3008 merges. Agreed.

**2026-12-22 · Plan GO, GK B (112), PR2 durable task (verbatim).**

> GK B (112), DC 32 PR2 plan: GO under F5–F10 as recorded, plus K1–K9 below. Record them in the issue file's Comments. Bring GK A in if feedback.py or feedback_template.py changes.
> Answers: (a) use its own status `budget_ended`. The same goes for `inputs_changed` and `interrupted`: none of them is converged, so all leave planning as it was before the run (the joint G3). Every reader of the log status (GET route, settle, peek, chat/inventory, frontend if any) maps each new status explicitly, with a test per status. An unknown status reads as not converged. (b) Factoring the resolver is OK as a pure move: copy master's compare test file into the PR and run it byte-equal (GK rule), and run it at the trial merge. No behaviour change.
> K1 Lease guard: save_round and finish write only while (owner_replica_id is this process) AND (the lease is unexpired) AND (the job status is running) AND (the run_id is current), all checked inside the same meta-locked change. One killing test per part (#1389).
> K2 Another replica's log: with an unexpired lease it is never settled from here. Once its lease has expired, settle and the boot sweep mark it interrupted, so it never stays "running" forever (#1058). Test both.
> K3 Single-flight: the module _LOCK is in-process only. Cross-process exclusion rests on enqueue_unique. Test that a second start, the same project from a second session or process path, is refused by enqueue_unique, not only by _LOCK (#1070).
> K4 F6 read: a busy or unreadable live fingerprint never counts as unchanged. A converged finish needs a fresh fingerprint read equal to inputs_at_start. If that read is unreadable or busy, the run ends `inputs_changed` (or an `inputs_unverified` of your choosing) and writes no planning record. The per-round check must not block on the writer lock (non-blocking acquire, GK B (101)). Test: the lock is held at the final boundary.
> K5 GET is a polled read: settle(wait=False) never blocks on the writer lock, and a held lock reads "could not check" in this server session, never a stale "running" asserted as fact.
> K6 F8: mark_attempt FAILED or stopped on every end path, a raise inside the driver included (finally). Clear any per-step marker in finally (#1454), with a test where the driver raises mid-round.
> K7 Private ctx: solving_context(private ctx) wraps the whole driver call, the restore included. The resident project's network, solver_state, revision and IC cache are unchanged (F5). The snapshot dir is removed in finally, even on a raise. Test it.
> K8 Routes: viewer → 403 on all three, plus a write-lock test per write route (#2679). Error kinds go in a .d fragment as `"error_kind"` literal dicts. At the trial merge run route_chat_disposition, project_route_acl_policy, write_surface_lock_policy, golden_coverage, tool_error_kind_manifest, smoke inventory/route_parity/control_matrix and json_fragments.
> K9 Mutants via mutants.py on feedback_run.py and the store diff, plus hand mutants on each K1 part and the K4 compare. Survivors are listed, and any called equivalent gets a probe.
> ~1,300 lines is within PR-SIZE-1.
