# Builder UVN6b8zK, session_01G7qCumW1EjKMH9VUN6b8zK

State at 31 December, about 14:10Z. Not closed: #3186 and #3416 stay with this session to their end (coordinator, 13:28Z); nobody else takes them. Nothing is unpushed. Each branch carries its own note, `.scratch/handover/work/<branch>.md`.

| PR | Branch | Head | State | Next step |
|---|---|---|---|---|
| #3186 | `claude/e6-04-critical-bus-carries-the-it-load` | 30220aed | Master 01dbd662 and #3600 @c1dc3027 merged in. Built: the ask of the app gatekeeper and second pass (a staged plan names the held-back critical load) and GK A2's ask (an assumed tank that holds is held back too). Prepush passes. | Asked on 30220aed: GK A2 (last change only), GK app, second pass 18, UX, Security. #3600 has moved on to a42376cb: join again only once it is on master. Then premerge and "ready for batch". |
| #3416 | `claude/real-starts` | ab6e1f19 (code: 5b86b274) | Every ask is built. GK OK (GK A2) @ab6e1f19, UX OK @5b86b274. Open: second pass 18, Security (renewal), Finance, who waits for figures. | The concentrator runs alone on this session's machine since 14:02Z: one hour with the app's limit, then up to six hours with the project's own limit. Its figures go into the PR's table, to Finance and the coordinator. Ammonia's end value by asset and both gaps are with Finance. Then premerge. |
| #3675 | `claude/journeys-goal-card` | 02b02393 | The one fix of the nightly browser check. Built on #3600 @a42376cb, takes over cf86fb68. GK app OK @3d2bdddc (02b02393 adds a note only). | Not pushed again unless the coordinator decides on the merge lead's wish to merge #3614 @6f2d5907 into it (asked, not answered). Second pass 17 and Security asked; then the owner's yes. |
| #3317, #3390, #3437, #3335 | their branches | untouched by me | Wait for the successor of #3295 on master and for the merge lead to name the commit. | Merge master once, checks, renewals. |
| #3343 | its branch | untouched by me | Waits for #3331 (batch 94). | As above. |

## Side branches worth knowing

- `claude/real-starts-wip`: the PR head plus `.scratch/real-starts/measure_examples.py`, the script behind the examples table.
- `claude/real-starts-with-3560-wip`: an earlier state of #3416 joined with #3560 @072d2cda (since reworked). It shows the one clash of meaning: #3560 refuses to age a network whose solve is marked stopped early, and the concentrator's plan with real starts stops at its time limit.
- `claude/e6-04-critical-bus-carries-the-it-load-wip`: behind the PR head now; can be deleted.

## Known limits and open points

- #3416: on a plan that runs into its time limit (the concentrator), the cost depends on the machine's speed, inside the stated precision. The last measurement shared the machine with other runs and came out 263,642 above the approved plan cost; coordinator and Finance know.
- #3416: a solve with held reserves that stops at its time limit is not tried again without the reserves.
- #3675: the guided tour's step 8 (`backend/data/guides/eh_fmea_guide.json`) still points at the old goal field; `smoke-guided.mjs` needs exact template names for its first click. Idea for the short mode, not built: the save-and-show part of the goal step on one quick template.
- #3675: prepush fails on ruff D213 in `.scratch/template-outage-data/measure.py`, a file of #3600's head.
- #3186: UX wish that can wait, `eh_review.py:382` says "Certification not decided".

Rules I worked by: one merge of master or of a named PR head per PR, never a batch's commit; no push to a PR in an open batch.
