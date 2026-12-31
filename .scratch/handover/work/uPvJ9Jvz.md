# Wave 3a builder (switchgear bays and campus cost stack): CLOSED

Session session_01G7qCuo5UfndinHuPvJ9Jvz, commissioned by the coordinator. Closed on the owner's wrap-up, 31 December about 12:00Z. Nothing is unpublished.

## PRs, in landing order (one stack, each merged into the next)

| PR | Branch | Head | State |
|---|---|---|---|
| #3224 | claude/campus-bays | d82df88950985aa3f9e49b067be529c923ae0859 | Ready for batch, reported. GK, second pass, Security, UX, FINANCE on this head. Lands right after #3383. Push nothing. |
| #3256 | claude/campus-bay-price | c40c06d6c93ce115b544417f19d97cb66ec8d894 | As #3224, same batch. |
| #3272 | claude/campus-not-costed | 667624dd45ccc6670f0ae8343e0099b0c14a997f | Holds #3617 @f354a821 (with #3606). GK, UX, FINANCE on this head; second pass and Security asked. Planned for batch 91. Goes to session_01G7qCuivkC63sLKhvoffYqe. |
| #3336 | claude/standing-boards | PR head is behind | Work on `claude/standing-boards-wip` @e27f192742 (holds #3272 @667624dd). Not on the PR: tests not through. |
| #3238 | claude/fault-motors | 47a9c2ccbd2ba957b313322912072558b3d0e5af | Holds master 20b89ef8. GK, UX on this head; second pass and Security asked. Goes to session_01G7qCuivkC63sLKhvoffYqe. |
| #3392 | claude/rating-names-assumed-fault-level | PR head 94c65c29 is behind | Work on `claude/rating-names-assumed-fault-level-wip` @a7bdeb8f4d: master merged, the gatekeeper's ask done. Not on the PR: no pre-push yet. |

Each PR's text starts with its state. Side branch `claude/campus-not-costed-wip` is the join as first made; it is in #3272 now and can go.

## Next steps

1. **#3272:** run all of `tests/gridspine` on 667624dd (my run showed one failure at 81 %, not named when I closed); fix or name it; then premerge and "ready for batch" to the merge lead, once second pass and Security are in.
2. **#3238:** premerge once second pass and Security are in; "ready for batch". Its joins with #3224/#3256, #3383 and #3239 are read by the gatekeeper.
3. **#3336:** on the side branch, run all of `tests/gridspine` (failures seen at 68 %, not named), fix; backend files `test_equipment_schedule`, `test_campus_draft_existing_mw`, `test_campus_du_draft`, `test_campus_electrical_service`, `test_campus_not_costed_readers`; page `tsc` and tests; solve the eight templates against #3272 (the PR claims no cost moves; tell the coordinator first if one does); pre-push; push to the PR; five reviews (it never had second pass or Security).
4. **#3392:** on the side branch: four backend files again, `test_microgrid_island_frequency.py` (the gatekeeper asks which parent broke it; it may pass now that master is in), pre-push, push to the PR, label `lands-in-batch`, then GK, second pass, UX, Security.
5. The ninth template (hybrid) was never measured for #3224: the measuring script skipped the price binding; its fix was with session_01G7qCumeDMXRJNgTZxjhsx4.

## Findings not on GitHub

- #3336: a cable marked `existing` that is retired before the study frees bays in `campus_standing.added_bays`. Not judged by the gatekeeper yet.
- #3272's join: a cable both not costed and left open had two purchase rows, now one. GK and finance have agreed (on the PR).
- #3238's merge: the joint search's held purchase crashed for want of two arguments; fixed in 47a9c2cc, and one of master's tests got 630 mm2 cables. GK agreed.

## Working rules that cost me time

- Backend tests in a second worktree import gridspine from the main checkout unless `PYTHONPATH=<worktree>` is set.
- The backend test run prints no "passed" line; read the exit code and grep for `^FAILED`.
- Under `lands-in-batch` CI skips the PR's own tests: run all of `tests/gridspine` before asking for renewals. Targeted runs missed failures three times.
- `node_modules` is only in the main checkout: link it into a worktree for `tsc`/vitest and remove the link after.
