# Builder UVN6b8zK, session_01G7qCumW1EjKMH9VUN6b8zK

State at 31 December, about 15:55Z. Not closed: #3186 and #3416 stay with this session to their end (coordinator, 13:28Z); nobody else takes them. Nothing is unpushed. Each branch carries its own note, `.scratch/handover/work/<branch>.md`.

| PR | Branch | Head | State | Next step |
|---|---|---|---|---|
| #3186 | `claude/e6-04-critical-bus-carries-the-it-load` | d8b5ba04 | Master 01dbd662 and #3600's final head a42376cb merged in. All review asks built. UX OK @30220aed. | Asked on d8b5ba04: GK A2, GK app, second pass 18, UX, Security. Then premerge and "ready for batch" (batch 92 or 93). |
| #3416 | `claude/real-starts` | f8db6fd1 (code: 5b86b274) | Every ask is built. GK OK @ab6e1f19, UX OK @5b86b274. Open: second pass 18, Security (renewal), Finance (ammonia is settled; only the concentrator is open). | The concentrator runs alone on this session's machine since 15:53Z: one hour with the app's limit, then up to six hours. Results about 00:00Z into the PR's table, to Finance and the coordinator. Then premerge. |
| #3675 | `claude/journeys-goal-card` | 54ca31d6 (final) | The one fix of the nightly browser check. Holds #3600 @a42376cb and #3614 @6f2d5907. Nothing is pushed after this head. | Asked: GK app, second pass 18, Security, UX; then the owner's yes through the coordinator. |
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
