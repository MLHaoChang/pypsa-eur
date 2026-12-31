# Builder UVN6b8zK, session_01G7qCumW1EjKMH9VUN6b8zK

State at 31 December, about 21:20Z. The builder session is done; it started nothing that still runs. Not closed: #3186 and #3416 stay with this session to their end (coordinator, 13:28Z); nobody else takes them. Nothing is unpushed. Each branch carries its own note, `.scratch/handover/work/<branch>.md`.

| PR | Branch | Head | State | Next step |
|---|---|---|---|---|
| #3186 | `claude/e6-04-critical-bus-carries-the-it-load` | 4c57ef23 | Holds #3600's final head; fits master. d8b5ba04 had engine gatekeeper, app gatekeeper and UX OK (the coordinator reported it approved). 4c57ef23 adds one test line (the fill guard that turned batch 93 red); app gatekeeper renewed on it. | Second pass 18: tests-only renewal on 4c57ef23. Then the merge lead takes it into the next batch. |
| #3416 | `claude/real-starts` | d6bbdcc4 (code: 5b86b274) | Every ask is built. Engine gatekeeper OK and Security OK @ab6e1f19, UX OK @5b86b274; later commits are notes only. | The concentrator's long run was lost after 361 s (machine restarted) and is NOT run again here: the coordinator gives it to another runner. What is known, the command and the script are in the branch note `.scratch/handover/work/claude-real-starts.md`, last section. After the figures: PR text, Finance, then second pass 18 and Finance give verdicts. |
| #3675 | `claude/journeys-goal-card` | 54ca31d6 (final) | App gatekeeper OK and UX OK on this head; taken into batch 90 by the merge lead. | Nothing from the builder. |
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
