<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 43 AC power flow for each stage of a staged plan (STAGED-AC-1)

Status: ready-for-agent once #3351 is live; GO with changes (GK GridSpine, 24 December, worked in); the first engine package after it (owner, 24 December)
Size: M, two PRs
Review: GK GridSpine, GK app, second pass
Blocked by: #3351 live; #3360 (part A, refuses this flow today), #3319 (changes `run_pf`), #3341 (`pf_parts.solve`), #3346 (the user's slack bus). #3330 is on master

**Goal:** A project with several investment periods gets an AC power flow for each period, with only the lines, transformers, generators and storage that stand in that period.

## Background, for a builder new to it

- A staged project has snapshots with two levels, (period, hour). Each asset has `build_year` and `lifetime`. It stands in period P when `build_year <= P < build_year + lifetime` and `active` is true.
- PyPSA 1.1.2's `network.pf()` ignores that: it uses every asset in every period. An overload in an early period stays hidden, and voltages look too good.
- #3360 therefore refuses the flow for such projects on every route. This issue replaces the refusal by the right flow.
- No shipped template has lines or transformers, so no template figure can move. It is for users' own grids. Test networks have to be built for it.

## Files

`services/solver/pf_seed.py` (`run_pf`, the one place both callers use), `services/ac_pf_service.py` (`run_ac_pf_stage`, its results and the tables it puts back), `services/solver/pf_parts.py`, `services/solver_service.py` (the "power flow only" mode), `services/period_utils.py` (`has_stages`, from #3360), `services/solve_rules.py`.

## PR 1: the flow

1. One flow per period inside `run_pf`: only that period's assets take part, only that period's snapshots are solved. Which assets stand: `services.adequacy.activity.active_mask`, no second rule.
2. The assets left out are hidden for the call only and put back afterwards, also after an error: `services/solver/inactive_parts.py` (`without_inactive`) does this for switched-off parts already. Extend it; no copy of it.
3. **Islands, slack and the phase-shift seed are found per period, not once.**
   - Slack: today's rule (`_pick_ac_pf_slack_bus`, with the user's setting of #3346) on the generators that stand in that period; no second rule. If the user's bus has no unit in service in one period, the result says so for that period only.
   - Bus and generator are named per island and period, with the MW and Mvar they had to make up. Where that is beyond the built size, the result says it. The voltage set point is that of the new slack bus.
   - Which part may be solved is decided by `pf_parts` (#3341), per period: a part fed only by a link or a storage is balanced at its own bus, a part where nothing needs power is no error. Refused by name and period: only a part that needs power in that period and has nothing that delivers it. `_delivered` sums the links' power over all snapshots, so it must see one period only; else a site fed from 2040 looks fed in 2030.
4. An asset that does not stand in a period reads 0 MW and 0 Mvar. Its loading reads "not in service", never 0 %, and does not count as judged or as the best value. A bus where nothing stands has no voltage: empty, not 1.0.
5. **Sizes.** The flow uses the size built (`s_nom_opt`, `p_nom_opt`). A line or transformer the plan has sized keeps the impedance of the size *entered* (E1-42):
   - A transformer that stands in the period, sized by the plan, with an entered size of 0: that period is refused by name, with "enter a size" (PyPSA gives NaN).
   - Built size other than the entered one: **no loading, voltage or loss in that island and period reads as a pass.** It reads "not judged" with the branch named, because with parallel paths a neighbour's loading can look too low. Figures may be shown with that mark; one over its limit stays visible as such. If the flow does not converge, the result names this as a possible cause.
   - Built size equal to the entered one: no mark.
6. If one period does not converge, the others keep their result; the run says which hours of which period failed, as it does per hour today.
7. #3360's refusal goes, on every route in the same PR. Its removal of old stored flows stays: they were calculated the wrong way. A new solve rule tells the two apart.
8. **No page shows a staged figure without its period.** Both PRs land together, or PR 1 keeps the readers of PR 2 on "not available yet for a project with investment periods".

## PR 2: what shows it and what reads it

1. Loading, voltage and losses per period on the results page, in the report and in the assistant's tools. The period is always named. The worst value over all periods is named with its period, never a mean.
2. The readers #3360 names (Compare on a saved project) show no old staged flow.
3. The N-1 screen and the exports (MATPOWER, PSS/E, PowerFactory): each states which period's grid it writes, or refuses. Point 3 of E3-11 (`.scratch/engine-check-2026-12-22/issues/` on the coordinator's branch) lists what is open. Fix here only what reads the flow; file the rest.
4. Wording by UX; Guided and Expert.

## Tests, each with a mutant that fails it

- **Two lines, the second from 2040.** 33 kV, each r 0.1 and x 1.0 ohm, 40 MW and 0 Mvar at the far end, slack at 1.0 per unit (`../repro/staged_flow.py`, PyPSA 1.1.2):

  | Period | Today, both periods the same | Right |
  |---|---|---|
  | 2030 | 20.037 / 20.037 MW, 0.9980 | **40.148 / 0 MW, 0.9956** |
  | 2040 | 20.037 / 20.037 MW, 0.9980 | 20.037 / 20.037 MW, 0.9980 |

  Mutant: the period's filter left out. By hand: losses are r x P² / V² = 0.1 x 40² / 33² = 0.147 MW; the rest is the voltage drop.
- The same with the first line's lifetime ending in 2040: 0 / 40.148 there. Mutant: lifetime ignored.
- **Each period equals a one-period project** with only its assets, bus by bus, to 1e-6. Do this on a ring with a phase-shifting transformer and two islands that join in the second period.
- The slack generator is retired in the second period: another one takes over and is named. Mutant: slack found once.
- After a flow, and after one that raised, all inputs of the network are byte-identical to before.
- A project with one period in which everything stands gives byte-identical results to master. A single period in which a switched-on part does not stand is refused by #3360 today and gets the new flow.
- **Sized transformer,** 200 MVA built, x 0.12, 150 MW and 50 Mvar through it: entered 200 converges at 0.9606 per unit without a mark; entered 50 does not converge and names the cause; entered 0 is refused.
- A second island whose slack does not change when the first one's is retired.
- A site fed only by a link that stands from 2040, load in both periods: 2030 refused by name, 2040 solved. Mutant: `_delivered` over all periods.
- The user's slack bus without a unit in one period.
- One ring line that comes later, so the start of the angles differs per period.
- One period that does not converge beside one that does. An abort in the middle: inputs back, no half result stored as complete.
- A load without a stated reactive demand gets the default for its kind (LOAD-PF-2) in every period.
- All nine templates: solve results unchanged. The five staged ones have no branch, so the flow has little to show there. The PR says so.

## Not in this issue

Load flow of outage states (07), checks at the grid connection per period (39), impedance of sized branches (E1-42).
