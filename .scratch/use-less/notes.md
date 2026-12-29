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
