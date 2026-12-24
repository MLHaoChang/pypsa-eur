<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 43 AC power flow for each stage of a staged plan (STAGED-AC-1)

Status: ready-for-agent once #3351 is live; the first engine package after it (owner, 24 December)
Size: M, two PRs
Review: GK GridSpine, GK app, second pass
Blocked by: #3351 live; #3360 (part A, refuses this flow today), #3319 and #3330 (both change `run_pf`)

**Goal:** A project with several investment periods gets an AC power flow for each period, with only the lines, transformers, generators and storage that stand in that period.

## Background, for a builder new to it

- A staged project has snapshots with two levels, (period, hour). Each asset has `build_year` and `lifetime`. It stands in period P when `build_year <= P < build_year + lifetime` and `active` is true.
- PyPSA 1.1.2's `network.pf()` ignores that: it uses every asset in every period. An overload in an early period stays hidden, and voltages look too good.
- #3360 therefore refuses the flow for such projects on every route. This issue replaces the refusal by the right flow.
- No shipped template has lines or transformers, so no template figure can move. It is for users' own grids. Test networks have to be built for it.

## Files

`services/solver/pf_seed.py` (`run_pf`, the one place both callers use), `services/ac_pf_service.py` (`run_ac_pf_stage`, its results and the tables it puts back), `services/solver/solver_service.py` (the "power flow only" mode), `services/period_utils.py` (`has_stages`, from #3360), `services/solve_rules.py`.

## PR 1: the flow

1. One flow per period inside `run_pf`: only that period's assets take part, only that period's snapshots are solved. Which assets stand: `services.adequacy.activity.active_mask`, no second rule.
2. The assets left out are hidden for the call only and put back afterwards, also after an error: `services/solver/inactive_parts.py` (`without_inactive`) does this for switched-off parts already. Extend it; no copy of it.
3. Islands, the balancing (slack) generator and the phase-shift seed are found per period, not once. A period whose island has no generator left is refused by name, with the period in the sentence.
4. An asset that does not stand in a period reads 0 MW and 0 Mvar there, never "no value".
5. Sizes: the flow uses the size built (`s_nom_opt`, `p_nom_opt`). A line or transformer the plan has sized keeps today's impedance (E1-42). Until that is fixed, the result names each such branch: "its impedance is that of the size entered". Never silent.
6. If one period does not converge, the others keep their result; the run says which hours of which period failed, as it does per hour today.
7. #3360's refusal goes, on every route in the same PR. Its removal of old stored flows stays: they were calculated the wrong way. A new solve rule tells the two apart.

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
- A project with one period gives byte-identical results to master.
- All nine templates: solve results unchanged. The five staged ones have no branch, so the flow has little to show there. The PR says so.

## Not in this issue

Load flow of outage states (07), checks at the grid connection per period (39), impedance of sized branches (E1-42).
