# Reviews of the one plan, 31 December 2026

Six independent readers, none told the coordinator's opinion. Their findings are worked in; this lists what was found and where it went.

| Reader | Main findings | Where |
|---|---|---|
| Order | packages waiting for each other (B1, B5), missing issues, wrong PR numbers | plan: packages, order |
| Inputs to results | several hardest years instead of one; a retired unit's replacement not in the search; cable length without failures; area limit not in the search; a loop without a stop; a taken design leaking into branches; two meanings of cheapest; money year | plan: rules 9 to 11, fixed first, B2 to B8, the long case |
| Completeness | all functions (481 and 15 new) have a package now; grid hand-over, page frame, fields for steps 9 to 14, blank and imported projects were unnamed; 14 functions in the wrong step; 15 new functions added | `functions.tsv`, C1 to C5, E2 |
| User's path | same input asked in several steps; data centre load too late; worst year not shown; closed rows say too little; missing states | template spec point 2, design rules, D1 |
| Design | site step and result crowded; red with several meanings; figures that contradict each other; Expert's work area covered; ideas for the picture, years and energy flow | design rules, last section |
| Assistant | last package was wrong: pages replaced earlier would break its links; goal, start and use of a design not possible by chat and owned by nobody | plan rule 8, C6 a and b, B5 b, E2 |

**Corrected against a reader:** weekly steps already weigh their real hours with #3579 (batch 83); averaging is the second package of its builder (STEP-AVERAGE-1). GridSpine-coherence 03 is done (#3167).

**Not checked by anyone:** that every engine marked "unchanged" really is; the code of the open PRs; reports' contents; dark theme, keyboard and screen reader; the assistant with a live model.

## Verdicts

| Reader | Round 1 | Round 2 (9fe4bf6304) | Round 3 (668c60b7dc) |
|---|---|---|---|
| Inputs to results | 7 must-fix | 1 must-fix | APPROVED |
| Completeness | 7 must-fix | 3 must-fix | APPROVED |
| User's path | 10 must-fix | 3 must-fix | APPROVED |
| Design | 5 main weaknesses | 4 must-fix | APPROVED |
| Assistant | 6 must-fix | APPROVED | APPROVED |

After round 3 only wording that the readers proposed themselves as "not blocking" was added. The approval covers the plan and the rules, not the old pictures and the prototype, which are redrawn to these rules, and no code.
