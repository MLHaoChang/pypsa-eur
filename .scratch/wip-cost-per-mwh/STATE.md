# Cost per MWh and engine check: state on 24 December 2026, 07:35 UTC

Working notes of the session that builds these PRs. Not for merging.

## Open PRs, all pushed
| PR | Head | State |
|---|---|---|
| #3066, #3181, #3182, #3293 | af8a6fad, f3111ab1, 3bb9dfd3, ae7b7941 | all OKs; in batch 25 (`claude/batch-1222-66`) |
| #3315 | 4a4165cb | all OKs; lands in one batch with #3327 |
| #3327 | 1cc989cc | all OKs; waits for the new head of #3131 (was 50487def) |
| #3337 (E1-46) | d4ea23a1 | UX OK; GK A2 and second pass (18) confirm this head; Security open; then "ready for batch" to the merge lead. Lands with #3264 and #3326, engine revision 5 |
| #3218 (E1-05) | 5d0f50fd | later commit 71c37a84 is on `claude/total-cost-co2-next`; waits for #3221 |

## #3327 with #3131
Merge #3131's new head into #3327 once. `network_rules(n, commercial=None, finance=None)` becomes one function that returns
`running_costs` 1 and `demand_months` 1 together; each part has its own guard, 0 when unreadable. `case_rules` keeps
`lcoe` 2. The router calls `network_rules(n, commercial, raw)`. Test: an unreadable part zeroes only its own key. Then
finance and second pass (17) read the merge. At that push, optional: the item's name in quotes, and #3315's half sentence
on what the estimate assumes.

## E1-35, one list of carrier names: branch `wip/one-list-of-carriers`
On top of #3337. Readers moved, three main test files and the type check pass; `f135.txt` lists the related test files and
`done135.txt` those that passed. Still to do: the rest of them, the nine templates before and after, trial faults, a
review, release note, PR text. `projectActions.switch.test.ts` only times out locally (5 s limit).
The PR after it: `study_chain/mix.py`, `commercial/participants.py`, `study/supply_architectures.py`, the renewable share,
and gridspine's `_AC`, with a solve rule.

## Others
- E1-26: branch `wip/stage-capital-build-year` (a47096dc), text `bodies/body126.md`. After #3218 and #3201; the
  breakdown's total equals the objective over all nine templates.
- E5-19: `claude/real-lcoe-base-year`; E5-03: `claude/fuel-price-growth`. After #3146 lands; tables solved again.
- Small: the colour of a passed certification (`text-success`), with one picture in light and dark.
- #3293, next push there: tests for three places, and a stored IRR of NaN.

Owner decisions: `.scratch/owner-decisions-2026-12-23.md` on `claude/coordinator-v104-1797911074`.
