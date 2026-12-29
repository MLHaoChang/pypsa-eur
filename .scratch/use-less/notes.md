# use-less notes (live state)

- Branch claude/use-less-messages = #3086 head 0a7532f39 + merge of #3475 head 26d1b6d35 (cca08743e). PR 1 commits on top.
- PR 1 (COMPACT-ALL-1, QUIET-NEWS-1, SONNET-NEXT-1, RENEW-PART-1 row): written; needs GK merge rules (session_01G7qCuiPdRtbxXd9HdkofsM), second pass (session_01G7qCuizSwCypztvkY7Pa1W), Security (session_01G7qCujAQDSLirD9kF13t6G, gate files). Approved head -> merge lead session_01G7qCujeeqpxzhbrTjaevGt.
- PR 2 (RENEW-PART-1): plan to GK merge rules + second pass first, build after GO.
- Coordinator session_01G7qCume5QucSBEEycvVWxS: only for decision/blocker and when both approved.

## Where I am (29 Dec)
- PR 1 = #3492 head 30ecaf37e: Security OK on that head (any new commit needs a new one). GK merge rules and second pass pending. Plan of PR 2 also sent to Security.
- PR 2: plan sent to GK merge rules and second pass (part rule in carries.py, limit 30 lines); build after GO, on a branch claude/use-less-renew stacked on PR 1.

## Security's conditions for PR 2 (GO as given, 29 Dec 02:32Z; I agree with all)
SECURITY carries only if every file changed since its OK is (a) a test or a note per gate_files.py, or (b) .ts/.tsx/.css under pypsa-gui/frontend/src/ outside api/ and auth/, old AND new content free (case-insensitive) of: innerHTML outerHTML insertAdjacentHTML document.write DOMParser srcDoc iframe <object <embed rehype href={ src={ url( @import window.location location.href|assign|replace window.open createObjectURL fetch axios XMLHttpRequest EventSource WebSocket sendBeacon serviceWorker localStorage sessionStorage indexedDB document.cookie postMessage eval "new Function" import(
Lines: added test lines not counted, removed ones counted, deleted test file always a hit; sum commit by commit from the OK sha (no net diff). Nothing carries if that reviewer's newest verdict is NOT OK.
Must-NOT-carry tests: line in project_acl.py; service reading n.meta; new dangerouslySetInnerHTML; risky word removed; file moved api/ -> pages/; deleted test; 16+16 lines; partly-gate file; NOT OK after OK; git/parser failing.
PR 2 needs Security's verdict on its exact head. GK and second pass GO still pending.

## PR 1 update
- GK NOT OK @30ecaf37e (3 asks) fixed, head 5d9e97b80; all three reviewers asked again.
- For the final report to the coordinator (GK's note): after #3492 lands, sessions already open need one message to update their main checkout (notes file current first; one above ~165k may compact at once).

## 29 Dec ~02:45Z
- PR 1 head 21c24001d (GK + second-pass asks). Second pass ask 3 (red conftest test) waits for #3086's new head (was 0a7532f3); merge it into PR 1 then.
- PR 2: GK and second pass GO with changes (all taken; their messages of 02:35Z). UX asked for its part (GK change 1/3); Security's GO covers its part. Before building the script: replay on real re-reviews of the last two weeks (savings; no NOT OK skipped); tell second pass first if savings are small.

## 29 Dec ~02:50Z: building PR 2
- All GOs in (GK, second pass, Security, UX: UX adds "changed line in a function/module statement with a user-facing sentence", `__doc__`, print criterion file:line).
- Design: all in scripts/coord/carries.py (+ template copy), `carries(..., reviewer=None)`, CLI 6th arg; premerge.sh passes reviewer; gates.py prints why. Stricter option wherever GOs differ (no hand merges; Security: tests, notes, frontend outside api/ auth/ free of risky words).
- Tests: test/test_coord_small_fix.py written (fails first). Then: premerge output + batch member tests, steward step 5, premerge comment, decision row RENEW-PART-1, release note, LEARNINGS. Then replay on 22-28 Dec re-reviews (for PR text), push, PR when? PR 2 is asked for: open it after PR 1 lands or stacked.
- PR 1: #3492 @21c24001 waits for #3086's new head, then one push; Security OK @21c24001.

## 29 Dec ~03:00Z
- PR 2 code done (carries.py, premerge.sh, gates.py, live+template, tests), uncommitted on claude/use-less-renew; test/test_coord_small_fix.py 40 passed; full coord run logging to scratchpad coord-tests.log.
- Left: steward step 5 (both), decision row, release note, LEARNINGS, commit+push, replay on real re-reviews, then GK/second pass/Security on the PR's head.

## 29 Dec ~03:30Z
- Coord tests green except the known red one from #3086 (two "other_two" test edits re-run). Steward, decision row, release note, LEARNINGS done. Still uncommitted.
- Replay of renewals 22-28 Dec (scratchpad replay/replay.py): UX 35 of 435 re-reviews would carry, Security 9 of 170, GK 1 of 429; NOT OK skipped: 0. Main blocker: hand-merged master (UX 160, GK 159). Second pass asked to be told if savings are small: tell them before commit goes to review.

## 29 Dec ~03:45Z
- #3492 head bbdbd657f (has #3086 7e727aee). PR 2 = #3498, head 5c5cd9156, subscribed. Head bbdbd657f/5c5cd9156 sent to GK, second pass (with replay numbers), Security.
- Next: CI, verdicts, premerge 3492 and 3498, `ready for batch <sha>` to merge lead; coordinator only when both approved (include: open sessions need one message to update the main checkout after #3492 lands). Notes commit stays local until a push is needed (a push voids OKs).

## Hand-off, 29 Dec ~03:40Z
- RENEW-PART-1: the owner chose "No, keep it aside" after the replay (UX 35/435, Security 9/170, GK 1/429, no NOT OK skipped). #3498 closed, branch claude/use-less-renew kept. Do not land it. The coordinator corrects the decision row in its next docs PR.
- #3492: head bbdbd657. SECOND PASS OK posted. Open: GK OK, SECURITY OK, CI, scripts/coord/premerge.sh 3492, then `ready for batch <full sha>` to the merge lead (session_01G7qCujeeqpxzhbrTjaevGt). Do not push it for RENEW-PART-1. Then report DONE to the coordinator, with GK's note: after #3492 lands, open sessions need one message to update the main checkout.
- If the rule is taken up again: hand-resolved master merges are what blocks most renewals.
