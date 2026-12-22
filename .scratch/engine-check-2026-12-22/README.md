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
| E8 The loops | `adequacy/` sizing, margin, Monte Carlo, coupling and frontier loops with `solver/sizing_cuts.py`; `study_chain/feedback.py`; frequency cuts, island tuning, reinforcement and unit scheduling in `gridspine/static/campus_*.py` and `campus_electrical_service.py`; reactive and voltage iterations; debt sculpting |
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

## How a loop is checked (E8, and E1 to E6 for a loop inside one engine)

Owner, 22 December: "if we run multiple loops through the different engines, we need to ensure that loops are also run correctly." A loop can be wrong while every engine in it is right.

1. **The table.** Per loop: what starts it, what each round reads and writes, what it cuts or changes, the stop rule and tolerance, the round limit, where the state is kept, and what the user sees at each end (converged, limit reached, stopped, failed).
2. **Every round uses the last round.** Trace one changed value through round 2 and 3: no engine reads the first design, a cached result or a file from before. Nothing carries over twice: load, cost and cuts are not added again each round.
3. **The end is the truth.** After the loop, run every engine once more from scratch on the final design. Each figure and verdict the loop reports is that run's figure, not one from the round before.
4. **It finds the right answer.** Compare with brute force on a case small enough to enumerate: does it meet the target, at the lowest cost, and does it miss a cheaper design? A cut never removes a design that meets the target.
5. **It stops for the right reason.** Reaches the round limit, moves back and forth between two designs, no design is possible, the target is already met in round 0, an engine fails in round 2: each case says so, and none reads as converged. An estimate too uncertain to decide is not a pass.
6. **It repeats.** The same start gives the same end; another start or a tighter tolerance gives the same design within the stated tolerance; Monte Carlo seeds are handled on purpose.
7. **Stop, cancel, server restart, second user.** The project holds the design from before or a complete round, never a mixture, and an old round never appears as the final result.
8. **Loops in loops, and loops after each other.** When the margin loop, the frequency cuts and the reinforcement all change the design, the first target is measured again on the last design. If one undoes what the other needed, the user is told.

## Nothing lost on the way (every area)

Owner, 22 December: "ensure correctness of information produced and make sure that no data is lost during the exchange that would cause a false result."

For every exchange (engine to engine, engine to file, file to engine, engine to screen, report, workbook, chat and export) keep a ledger in the area's file:

1. **Count and sum on both sides.** Elements by type, MW, MWh, Mvar, cost and hours, sent against used. The difference is zero, or every missing item is named to the user with its reason.
2. **Element by element, not only totals.** Two faults can cancel in a sum. Compare each name with its values, and look for renamed, merged, duplicated and re-ordered items, and for names that differ in case, spaces or accents.
3. **Follow what goes missing.** NaN, None, empty and zero kept apart; defaults that fill a gap silently; `dropna`, inner joins, `reindex`, `fillna`, `get(..., 0)`, `errors="coerce"`, broad `except`, truncated lists and rounded values on the way. Each such place on a path that feeds a figure is listed with its verdict.
4. **Send something the receiver cannot use** (an unknown carrier, a two-port link, a unit without a rating, a series with a gap, another time step, another currency) and check that the receiver names it and marks its own result as incomplete.
5. **The verdict.** A pass, a cost or an availability computed from an incomplete exchange must read "not checked" or name what is missing. A pass on incomplete data is an A.

## Where each input comes from (every area)

Owner, 22 December (SOURCE-FLAG-1): "if an engine uses data outside of the results of the previous engine ... flag them as default or flag them as calculated using reasonable assumptions or industry data or library or calculation or whatever makes sense ... but give the options so that they can be updated." The owner's example is reactive power, which can be set from the grid code and then calculated.

Every input an engine uses that is **not** a result of the step before it gets a row in the area's file: name, value, unit, engine and `file:line`, and

1. **Source**, one of: result of a step (named) · typed by the user · read from a file · grid code or standard (edition, clause) · library or datasheet · calculated (formula, and the source of each input) · research or industry figure (citation) · default without a source.
2. **Shown?** Does the user see the source where the figure is used, in Guided, Expert, report, workbook and chat? A verdict or cost that rests on an assumed value says so beside it.
3. **Can be changed?** Where the user changes it, which other choices are offered (for reactive power: the grid code's requirement, a power factor, a library value, a typed value), whether "back to the suggested value" exists, and whether the later steps then read out of date.
4. **Survives?** Source and typed value stay through re-solve, copy, export and import; a typed value is never replaced silently.

The label follows the weakest input: a value calculated from an assumed one is itself "calculated, from assumed values". An input that feeds a figure or a verdict without its source being shown is a B; one the user cannot change is a C; a constant in code with no source at all is a B with a proposed source.

## Findings

One file per finding in `issues/`, `<area>-<nn>-<slug>.md`, with a `Status:` line (`docs/agents/triage-labels.md`): what is wrong in one plain sentence; the smallest reproduction with the command; the engine's number and the right number with its source; who sees it; the line at fault; the fix and its test. Ranked:

- **A** a wrong figure or verdict shown as right
- **B** a hand-off that loses, changes or ages a figure without saying so
- **C** a refusal or gap that blocks the flow
- **D** wording, precision, a missing note

Search first: `git grep` in `.scratch/`, `GRIDSPINE` coherence issues 01-30, `dc-template-coherence-*`, `adequacy-loops`, `finance-engine`, `study-harness`, and the open PRs. A known fault gets one line with its issue or PR number in the area's README, no new file.

An engineering choice that is defensible but unstated is a D with the choice named, not an A.

## What stays

Each checked figure leaves a test in `tests/` or `pypsa-gui/backend/tests/` with the independent value and its source written next to it, so the check keeps running. E7 leaves one chain test per use case, E8 one small brute-force case per loop.
