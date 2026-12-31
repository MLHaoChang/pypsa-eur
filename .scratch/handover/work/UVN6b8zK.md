# Builder UVN6b8zK, session_01G7qCumW1EjKMH9VUN6b8zK: closed in the wrap-up

State at 31 December, about 14:00Z. Nothing is unpushed. Every open PR below goes to `session_01G7qCunEoU4EQ21Nzw9RPkd` (the coordinator's word for #3186, #3416 and the rest of wave 1; #3675 is a check and falls under "everything else"). Each branch carries its own note, `.scratch/handover/work/<branch>.md`.

| PR | Branch | Head | State | Next step |
|---|---|---|---|---|
| #3186 | `claude/e6-04-critical-bus-carries-the-it-load` | 9df0fcdf | Master 01dbd662 and #3600 @c1dc3027 merged in. The one ask of the app gatekeeper and the second pass on 94447b33 (a staged plan names the held-back critical load) is built. Prepush passes. Verdicts so far: GK OK and UX OK @6dc9ceeb, UX OK @94447b33. | Asked on 9df0fcdf: app gatekeeper, second pass 18, UX, Security, and GK A2 for a carry of the engine OK over the join. #3600 has moved on to a42376cb: join it again only once it is on master. Then premerge and "ready for batch". |
| #3416 | `claude/real-starts` | ab6e1f19 (code: 5b86b274) | Every ask on 0823886e and on be05bbc9 is built. Asked on 5b86b274: GK A2 (one reading), second pass 18, Finance, Security, UX. | Measure the concentrator once more alone on a quiet machine, renew the PR's tables, collect the verdicts, premerge. Does not hold #3560. |
| #3675 | `claude/journeys-goal-card` | 02b02393 | The one fix of the nightly browser check (red on master since 30 December). Built on #3600 @a42376cb, takes over the repair of cf86fb68. Three gate files. Full mode: 3 of 3 on this head, 10 of 10 on its first version. | GK app, second pass 17 and Security on the exact head, then the owner's yes through the coordinator. Not proven: `smoke-guided.mjs` (stops at master's own first click). |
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
