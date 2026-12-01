## Changes proposed in this Pull Request

Assistant assurance issue 11, slice S4 of 4 (`.scratch/assistant-assurance/issues/11-required-guards-and-effect-verification.md`; plan GO from GK B (77) with conditions 1–3). It builds on S3 (#2200). This is the last slice. Issue 11 stays **open** on the A3.5 pre-effect authorized-path clause ([issue 39](../blob/master/.scratch/assistant-assurance/issues/39-pre-effect-authorized-path-check.md)).

**A3.6 gap found and fixed.** In a plan step, a `bulk_update_components` whose handler also set Bus B1 `v_nom` read `_outcome` partial/extra_edits on its tool_result. Yet the step and the task read **completed**. The loop settled the step (`finish_step`) before projecting the write's own read-back, so the step saw only the edit card's verified rows.
- `harness/loop.py`: for a plan step with a write note, `outcomes.project_write` runs once, before `finish_step`, and goes in as `outcome=`. The issue-04 projection reuses that same block (one read, one verdict). A raising read gives `uncertain`/`read_failed` to both, never a second read.
- `services/assistant_tasks.py`: `_outcome(..., block)` makes a write outcome other than completed or unverified **uncertain** (needs review). `resolve_task_step` then completes it only from native evidence and the user's destructive confirmation. With no block the verdict is today's. An `_outcome` key inside the result is never read.

**Tests** (`tests/assurance_acceptance/test_p3_resolution_evidence.py`, 38). Each names its function and feeds model- or handler-authored text or JSON claiming success. By A3.6 clause:
- **Extra edits, partial writes:**
  - `finish_step` via real dispatch (red first);
  - the block for partial, uncertain and failed;
  - a forged `_outcome`, alone or against the harness block;
  - one read, with the tool_result and the step sharing that block;
  - a raising read;
  - read and job steps unchanged;
  - an untasked write still projected.
- **Wrong read-back:** `resolve_task_step` via a real `edit_card.reread` on the baseline network. A receipt the network does not hold is refused; one it does hold stores the fresh read, never the claim.
- **Mismatched artifacts and jobs (`_native_evidence`):**
  - a report whose document does not load;
  - a queue that did not complete;
  - a run record that is missing, failed, another job's, objective-less or stale.
- **Late worker, duplicates, the model's word alone:**
  - a late receipt stores the harness record, not the caller's JSON;
  - no evidence plus a claim is refused;
  - a completed step is neither resolved nor retried again (`task_resolution_not_needed`, no handler call).
- **GK B condition 3, one per function:**
  - `durable_conversation.reconcile_effects` (`test_durable_conversation_reconcile.py::test_a_model_claim_never_resolves_an_entry`): no chat tool reaches it, and JSON or text claims are refused whole;
  - `experiment_reconciliation.reconcile_experiment` (`test_experiment_reconciliation.py::test_a_model_supplied_receipt_never_reconciles`): zeros, upper-cased or text receipts are refused. A project holds one armed experiment, so "another experiment's receipt" is covered by the existing stale and foreign tests, as the docstring says.

Local runs:
- the assurance-acceptance suite reached 84% with no failure before the run's 1700 s cap;
- task, reconcile, reliability and restriction suites: 304 passed.

**Mutants** (base S3 `be4a8899`, target `test_p3_resolution_evidence.py`; `.scratch/claude-aa-11-s4-resolution-evidence/mutants.md`):
- assistant_tasks.py: 6 of 6 killed.
- loop.py: 6 of 10 killed by the run, plus 3 more after tests were added (checked by hand). The one equivalent: dropping `task_ticket` from the guard, because with no ticket the early block equals the projection's.

**CI fix (GUI backend shard 6/8 at 07a03045):** the export read-back (`harness/outcomes.py::_match`) compared a solved network's all-zero `Bus.p` with the NetCDF file. The file does not write that series (it equals the attribute's default), so the export read `not_as_network`. Before S4 that verdict only showed in the tool result. S4 settles a plan step on it, so `test_assistant_provider_parity::test_task_preview_solve_chart_export_delivery_native_streams` stalled at the export step (4 providers). Now a series column one side lacks is compared as that attribute's default, never as missing. A non-default value the file lacks still reads uncertain (`test_outcomes_match_fills_only_a_missing_series_with_its_default`). Mutants are in mutants.md.

**mp-code-review:** fixed:
- a raising read-back gave a second read;
- a forged-`_outcome`-alone case was missing.

Left as a follow-up: a timed-out plan-step write's late return, and a confirmed re-read, still complete a step from row checks alone and ignore extra edits. Both need the user's destructive confirmation. Filed as [issue 45](../blob/master/.scratch/assistant-assurance/issues/45-tasked-late-write-reconcile-extra-edits.md).

**Docs:**
- coverage ledger rows A3.5 (partial, issue 39) and A3.6 (S2–S4; gaps: S3's second chat, issue 45);
- a session-handoff entry;
- issue 11's Status: not done, with the A3.5 pre-effect clause outstanding and linked to issue 39.

Skipped / risk:
- Issue 11 does not close: A3.5 is open (issue 39), and so are issue 45 and the S3 second-chat gap.
- Each new assertion is local to the plan-step write path. Ordinary turns were not changed.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked. (AI-generated: written by Claude Code.)

Session: session_01G7qCunb4sgvGxPQ7eWh3kQ

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunb4sgvGxPQ7eWh3kQ
