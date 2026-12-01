## Changes proposed in this Pull Request

Assistant assurance issue 11, slice S2 (`.scratch/assistant-assurance/issues/11-required-guards-and-effect-verification.md`; plan GO from GK B (77), with Q1 option 1 and Q2 option 1; UX 36 GO with conditions a–e). It builds on S1's effect map (#2188).

A call to an effectful tool that `harness/effect_map.py` maps to `unverified` (nothing independent reads its effect back) now carries the outcome `unverified` ("Done, not checked"). It never reads `completed`, whatever the handler returned.

- `harness/outcomes.py`: `VERSION` is now 2 and `unverified` joins `OUTCOMES`. `outcomes.unverified(tool, result, receipted)` returns the block. There is no block for a tool with a stronger adapter or no effect, for a result that reports its own failure, or for a call the harness's edit card receipted (`receipted`, never a key in the result). A string or list result is wrapped as `{"_outcome", "result"}`.
- `harness/loop.py`: ordinary turns attach the block. Checked (assurance) turns keep their own `_assurance` projection, and external MCP calls get nothing, as with the sibling blocks.
- `services/assistant_tasks.py`: steps still read `completed` (Q2 option 1). `verified` is computed from the tool name at read time (`_verified`), never from a stored flag or result field. The task view rolls up `verified: false`, `unverified_steps` and a `verification` sentence. `finish_step` stores `verified` as a record only.
- **Narrowing for GK B to confirm.** In `_native_evidence`, only the late receipt (the handler's own return) is refused for an unverified tool. Its independent evidence (queue, report, run, edit re-read) still counts; the code falls through to those paths. `reconcile_experiment` (experiment ledger receipts) and `durable_conversation.reconcile_effects` (thread effect entries) never read task steps, so they are unchanged.
- Frontend: `toolOutcome.ts` accepts block versions 1 and 2; anything else reads uncertain (fail closed). `activityWords.ts` adds "Done, not checked" and the `TOOL_OUTCOME_TITLES` tooltip. `ChatPanel.tsx` adds only a `title=` on the tool line (no style change).
- The prompt line and its pin are in `test_harness_prompts.py`.
- Follow-ups filed: issues 39 (pre-effect authorized-path check, A3.5), 40–43 (read-back adapters per tool family) and 44 (the task step mark, which UX 36 deferred).

**Every consumer of `OUTCOMES`:**
- `guards.py:443`: counts failed/denied only, so `unverified` is neutral.
- `job_holds.open_on_outcome`: reads `uncertain` on SSE tools only.
- `confirm.py` and `guards.denied`: build denied blocks only.
- Frontend: `toolOutcome.ts`, `ChatPanel`, `MemorySettledLine` and `activityWords`.
- The pin is `test_p3_denied_words.py:69`.

**Tests:** `tests/assurance_acceptance/test_p3_unverified_outcomes.py` covers GK B's S2 list:
- `{"ok": true}` reads unverified, never completed;
- an adapter tool is never downgraded;
- a two-step plan with one read-back step and one unverified step;
- a result claiming `"verified": true` stays false;
- a legacy step with no `verified` key is refused;
- a stored v1 block renders as before (`toolOutcome.test.ts`).

It also covers the calls the block skips and live-only rollup. Version-2 pins are updated across `test_p3_*`.

The affected-tests run gave 113 pass and 2 fail (`.scratch/claude-aa-11-s2-unverified-outcome/affected-tests.txt`):
- `test_harness_provider_parity.py` is environmental. The stub connection fails through the container proxy, the same way on master.
- `test_tool_fragments.py` came from S1 and was fixed on #2188, now merged.

**GK B (77) NOT OK @ff9f83ea, both asks fixed:**
1. The loop passes `receipted` (the edit card attached the receipt) to `outcomes.unverified`. It no longer tests for an `_edit_receipt` key. On the card path, the merge drops the handler's own `_edit_receipt`, so the harness's receipt always wins. Tests: `test_a_handlers_own_receipt_key_off_the_card_path_reads_unverified`, `test_on_the_card_path_the_harness_receipt_replaces_the_handlers` and `test_a_call_the_edit_card_receipted_gets_no_block`.
2. A string or list result is wrapped as `{"_outcome", "result"}`. Test: `test_a_string_or_list_result_is_wrapped_with_its_block`.

**Mutants** (`scripts/coord/mutants.py`, base S1 head, target `test_p3_unverified_outcomes.py`):
- `outcomes.py`: 20/20 killed.
- `effect_map.py`: 1/1 killed.
- `loop.py`: 15/17 killed. Both survivors are equivalent:
  - `:4838`, the verified conjunct dropped. `outcomes.unverified` re-checks `EFFECTS` and returns None for a verified tool, so only a model-object result's dict coercion differs.
  - `:4850`, `or {}`. `unverified()` returns None for a None result, so the fallback is never reached.
- `assistant_tasks.py`: 19/19 killed after the last added test.

**mp-code-review:**
- Fixed: the `_native_evidence` early return, which also dropped independent evidence.
- Kept, with reasons:
  - The task view counts an edit-card step of an unverified tool as unchecked even when its card read back. This under-claims (fail-safe) while the chat line does not; aligning them is a follow-up.
  - The loop's third copy of the outcome-merge dict, and the `unverified`/`unchecked`/"not checked" naming, are judgement calls. The names follow UX wording and the code they sit beside.

**UX note (UX 36, not blocking):** the Guided fallback phrase "use set report template" reads awkwardly and now shows on about 190 tools. The plain-words tool row belongs to the viewer role's issue 10 and is named there as a follow-up.

**Shots:** `.scratch/assistant-assurance/shots/aa11-s2/*.small.png` (Guided and Expert).

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked. (AI-generated: written by Claude Code.)

Session: session_01G7qCunEsgpu2EMgokzDARu

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunEsgpu2EMgokzDARu
