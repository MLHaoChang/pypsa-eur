AA issue 11 builder (session_01G7qCujDjPCFXakH5F3kfeo) hand-off. Coordinator: ng8T, session_01G7qCung8Tu3218UfNNg9b5.

#2188 (S1), driven by this session at the coordinator's request
- Head 17f408190429fda7c28896c179c3c7f91cbd3fba. It is a test-only commit on top of 2f8e91fc:
  - test_tool_fragments excludes the EFFECTS contract key;
  - test_chat_pre_dispatch_validation expects required_guard_failed, because the guard now runs before the courtesy validator.
- Those were CI's only two reds on 2f8e91fc (shards 7 and 2).
- Prepush PASS. Subscribed to the PR.
- GK B OK @17f408190429fda7c28896c179c3c7f91cbd3fba: https://github.com/MLHaoChang/pypsa-eur/pull/2188#issuecomment-7305233866. CI was running at hand-off (9 green, 8 backend shards in progress, none red). A send_later check-in (trig_018UquUFT4i5JApbnYwaSa7d, 09:36Z) is armed in this session.
- Still to do: `premerge ok <sha>` to the coordinator once green.

S2 (claude/aa-11-s2-unverified-outcome), no PR yet
- Left items 1–3 are done. The affected run gave 113 pass and 2 fail (provider-parity env; the S1 fragment test, fixed on #2188).
- UX 36 says the shots read right and will post its verdict on the PR head. Send it the PR link.
- GK B was told of the narrowing: reconcile_experiment and reconcile_effects never read steps.
- Fixed from mp-code-review: `_native_evidence` now falls through for unverified tools.
- Mutants: all real survivors are killed. Two equivalents in loop.py:4838 and :4850 are listed in the PR body.
- Follow-up issue 44 is filed (step mark). The release note is added.
- The PR body is ready in .scratch/claude-aa-11-s2-unverified-outcome/pr-body.md.
- Next steps:
  1. After #2188 merges, merge master into S2.
  2. Run prepush, then open the PR with that body.
  3. Ask GK B and UX 36 for OKs, and drive CI.

S3 (claude/aa-11-s3-write-holds, stacked on S2; worktree /home/user/aa11-s3)
- GK B gave plan GO; the conditions are in .scratch/claude-aa-11-s3-write-holds/plan-go.md.
- Built: write holds in job_holds.py and loop.py, plus tests/assurance_acceptance/test_p3_write_holds.py (21 tests, no sleeps). The release note is added.
- Fixes from mp-code-review:
  - the serve/check race;
  - a served outcome that cannot be read;
  - write-note watch release;
  - abort_simulation is never held.
- Head be4a8899. All 27 tests in test_p3_write_holds.py pass, as do the job-hold suites.
- Affected run (before the fixes): 37 pass, 1 fail (provider-parity env). Re-run it after merging S2.
- Mutants: the first run had 20 survivors; tests for the real ones are added. Triage is in .scratch/claude-aa-11-s3-write-holds/mutants.md. Re-run `scripts/coord/mutants.py` on job_holds.py and loop.py (base: the S2 merge-base) to confirm. Never edit the worktree while mutants run, since its restore overwrites edits.
- PR body to-dos:
  - Known gap: another chat on the same project is not held (session._holds is per session).
  - A served late exception is a tool_result with error_type and the outcome uncertain/late_exception, never a tool_error.
  - test_only_a_message_the_person_typed_ends_the_turn reads the source; this is brittle and says so.
- Opens after S2 merges.

S4 (A3.6 resolution-evidence tests, ledger, session-handoff, issue Status) has not started. GK B's S4 conditions:
- each A3.6 test names its function and feeds model text or JSON that claims success;
- issue 11's Status names the A3.5 pre-effect path clause as outstanding, linked to issue 39, and does not read done.

Other worktree: /home/user/aa11-s1 (#2188). Its node_modules is a symlink to the main checkout's.
