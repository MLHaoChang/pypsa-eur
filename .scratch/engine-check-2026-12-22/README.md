<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Engine check, 2026-12-22

Owner's request: check the engines for capacity expansion, load flow, control design, reliability, economic assessment and the rest in full detail, make sure there are no mistakes, and make each result flow into the next step without a break.

The GridSpine coherence review of the same day (`.scratch/gridspine-coherence-2026-12-22/`) traced the joins by reading. This check **recomputes**: a figure counts as checked only when something other than the engine under test gave the same number.

## Areas

| Area | Engines |
|---|---|
| E1 Capacity expansion and dispatch | `services/solver/`, commitment, multi-period, losses, `commercial/lp_bindings.py`, fuel curves, sizing loops where they cut the solve |
| E2 Load flow and faults | `ac_pf_service.py`, `loadflow_summary.py`, `flow_service.py`, `gridspine/static/` (contingency, short circuit, planning criteria, reactive, reinforcement), PSS/E and PowerFactory round trips |
| E3 Control design and dynamics | `static/frequency.py`, `island_sc*.py`, `voltage_control.py`, `campus_island_tuning.py`, `control_strategy.py`, `campus_milp.py`, `.dyr`, EMT packs, `readback/judge.py` |
| E4 Reliability | `services/adequacy/`: COPT, Monte Carlo, ELCC, zonal, RBD, RAM, FMECA, common cause, island survival, `dc_backup.py`, margin and coupling loops |
| E5 Economic assessment | `services/finance/`, `business_case/`, `compare/economics.py`, `commercial/` tariffs, contracts and gap, `ic_sensitivity.py`, `market_prices.py`, study cost per MWh |
| E6 Site, power quality and grid codes | `grid_readiness.py`, `dc_architecture.py`, `dc_cooling_plant.py`, `dc_load_profile.py`, harmonics and filters, `campus_grid_code_service.py`, `grid_codes.py`, equipment schedule |
| E7 The chain | every hand-off between the areas above, on whole projects |

## How an engine is checked (E1 to E6)

1. **Inventory.** List every figure the engine gives to a user or to another engine: name, unit, sign, base (MVA, kV, currency and price year, hours or period-weighted), formula in one line, `file:line`, and what it assumes. This table is the coverage list; a figure left unchecked says so there.
2. **Recompute** each figure independently, with the strongest of these that applies: a published benchmark with its source (for example IEEE RTS-79 for LOLE, the IEC 60909-4 examples for fault levels, IEEE 14 and 39 bus cases for load flow), a closed-form case small enough to do by hand, a second tool already installed (pandapower, plain PyPSA/linopy, scipy, numpy-financial), or a brute-force enumeration. Copying the engine's own formula into a test checks nothing.
3. **Balances.** On two shipped templates: energy in = energy out per hour and bus; the solver's objective = the sum of the cost lines shown; period weights count once; nothing is lost or doubled between totals and their parts.
4. **Metamorphic cases.** Double the load, scale the units, reorder rows, split one unit into two halves, switch an asset off, set it to zero, add an unused asset, one period against the same period twice. State what must happen, then check it.
5. **Edges.** Zero, missing, switched off, retired, negative price, islanded, single hour, leap year, 50 and 60 Hz, multi-period, extendable but unsolved, solve failed or stopped early. A wrong number without a message is the worst result; a refusal that names its cause is a correct one.
6. **Read the maths** where a case disagrees: find the line, not only the symptom.

## How the chain is checked (E7)

One whole project per use case (independent power producer, data centre, microgrid) from inputs to report, in the order the app gives. For each hand-off: the quantity, who writes it, who reads it, unit and base on both sides, and the two numbers side by side. Then change one input at the start and check that every later step says it is out of date, and that running the steps again brings every figure into line. Then the order itself: can a step run before the one it needs, does the user have to type a result from one step into the next, does something found late (a reinforcement, a frequency limit, a reliability shortfall) reach the steps before it.

## Nothing lost on the way (every area)

Owner, 22 December: "ensure correctness of information produced and make sure that no data is lost during the exchange that would cause a false result."

For every exchange (engine to engine, engine to file, file to engine, engine to screen, report, workbook, chat and export) keep a ledger in the area's file:

1. **Count and sum on both sides.** Elements by type, MW, MWh, Mvar, cost and hours, sent against used. The difference is zero, or every missing item is named to the user with its reason.
2. **Element by element, not only totals.** Two faults can cancel in a sum. Compare each name with its values, and look for renamed, merged, duplicated and re-ordered items, and for names that differ in case, spaces or accents.
3. **Follow what goes missing.** NaN, None, empty and zero kept apart; defaults that fill a gap silently; `dropna`, inner joins, `reindex`, `fillna`, `get(..., 0)`, `errors="coerce"`, broad `except`, truncated lists and rounded values on the way. Each such place on a path that feeds a figure is listed with its verdict.
4. **Send something the receiver cannot use** (an unknown carrier, a two-port link, a unit without a rating, a series with a gap, another time step, another currency) and check that the receiver names it and marks its own result as incomplete.
5. **The verdict.** A pass, a cost or an availability computed from an incomplete exchange must read "not checked" or name what is missing. A pass on incomplete data is an A.

## Findings

One file per finding in `issues/`, `<area>-<nn>-<slug>.md`, with a `Status:` line (`docs/agents/triage-labels.md`): what is wrong in one plain sentence; the smallest reproduction with the command; the engine's number and the right number with its source; who sees it; the line at fault; the fix and its test. Ranked:

- **A** a wrong figure or verdict shown as right
- **B** a hand-off that loses, changes or ages a figure without saying so
- **C** a refusal or gap that blocks the flow
- **D** wording, precision, a missing note

Search first: `git grep` in `.scratch/`, `GRIDSPINE` coherence issues 01-30, `dc-template-coherence-*`, `adequacy-loops`, `finance-engine`, `study-harness`, and the open PRs. A known fault gets one line with its issue or PR number in the area's README, no new file.

An engineering choice that is defensible but unstated is a D with the choice named, not an A.

## What stays

Each checked figure leaves a test in `tests/` or `pypsa-gui/backend/tests/` with the independent value and its source written next to it, so the check keeps running. E7 leaves one chain test per use case.
