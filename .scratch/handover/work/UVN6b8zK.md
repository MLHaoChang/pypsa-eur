# Builder UVN6b8zK, session_01G7qCumW1EjKMH9VUN6b8zK

State at 31 December, about 12:00Z. Each branch has its own note under `.scratch/handover/work/<branch>.md` on that branch.

| PR | Branch | Head | State | Next step |
|---|---|---|---|---|
| #3186 | `claude/e6-04-critical-bus-carries-the-it-load` | 94447b33 | master 01dbd662 and #3600 @c1dc3027 merged in; prepush, parity fixture, tripwires, template names and QA drivers pass. GK A3 and UX approved 6dc9ceeb. Asked on the head: GK app (five frontend joins), second pass 18, Security, UX (new join). | Engine gatekeeper for the head (GK A3's session is closed; coordinator asked). Then premerge and "ready for batch". |
| #3416 | `claude/real-starts` | be05bbc9 | All asks of Finance, both gatekeepers and the second pass are built and pushed; prepush passes. Asked: second pass 18, Finance, Security, UX. | Engine gatekeeper (as above). Eight-example table on the head against the master it builds on (running), mutant run, then premerge. The head does not hold #3560. |
| #3675 | `claude/journeys-goal-card` | c7af43bb | New, test script only: the nightly journeys set the reliability goal in its card. Full mode 10 of 10. GK app asked. | Its CI, premerge, "ready for batch". |
| #3317, #3390, #3437, #3335 | their branches | untouched | Wait for the successor of #3295 on master and for the merge lead to name the commit. | Merge master once, checks, renewals. |
| #3343 | its branch | untouched | Waits for #3331 (batch 94). | As above. |

Rules I work by: one merge of master or of a named PR head per PR, never a batch's commit; no push to a PR in an open batch.
