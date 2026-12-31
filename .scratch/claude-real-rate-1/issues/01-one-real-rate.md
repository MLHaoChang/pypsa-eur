# 01: The sizing solve and the finance step use the same rate

Status: claimed; both plan verdicts are GO WITH CONDITIONS, code is WIP on `claude/real-rate-1`; REAL-RATE-2 plan is with GK finance (3), GK app (8) and the owner; partly done (#3116), checked 2026-12-30; left: The second change the issue asks for is missing: an older template project (7 %, inflation 0) is not corrected when opened, with the one-time message and the way to set it back.

Owner decision REAL-RATE-1 (22 December 2026). Read on master `05ac647b`; nothing solved yet.

## Problem

LP costs are constant money. The LP annuitises them at the nominal 7 %, and discounts between periods at a "real" 7 %, because no template sets `inflation_rate`. The finance step escalates at 2 % and discounts at 7 %, which is 4.902 % real.

## Plan

1. `real_rate(nominal, inflation)` in `services/solver/periodized_costs.py`; the annuity and `auto_discount_factors` both use it.
2. An asset's stored `discount_rate` stays nominal, like the project's. `fill_periodized_cost_defaults` converts it for the length of a solve or report and restores it.
3. All nine templates write `inflation_rate` from their own finance block.
4. Stored annual battery costs are recalculated at the real rate.
5. A PPA with `changes_dispatch` true is deflated by the LP inflation (no template has one). The base year to use is a question to GK finance.
6. New config field `annuity_rate_basis`. A stored config without it and with inflation not 0 loads as "nominal", the old calculation.
7. Every other reader of the rate gets the real one (list below).

## Prices in the nine templates

- Fixed in nominal money: the hybrid plant's two PPAs only (65 and 50 EUR/MWh, indexation 0). `changes_dispatch` is false, so the LP never sees them.
- Constant money: energy price profiles, network tariffs, fuel and mainland energy costs, battery wear, value of lost load, lost production, reference H2 and ammonia prices, investment, fixed O&M.
- The CO2 path (80 and 120 EUR/t) is stated in 2020 money. `eh_ammonia.py` adds it unconverted to the ammonia purchase price. Not part of this package.

## Conditions of GK A2 (10): GO WITH CONDITIONS, 22 December

A. Agreed: the asset's rate stays nominal and the fill converts it.
B. Agreed: the reliability investment uses the project's rate. Say for each writer of a rate which one it leaves; a pack rate labelled real is never written as nominal beside another project rate. The label is GK finance's.
C. Places outside the fill: `diagnostics.py` (own annuity), `objective.budget_coefficient`, `split_storage.pack_capital_costs`, `island.cut_estimates`, gridspine's campus assets.

1. Every priced asset is converted, once. Inside an active fill nothing converts again; a blank rate filled by a nested fill gets the real rate. The marker goes by object, so a plain `network.copy()` loses it: list every copy made while a fill is active, test a copy of a filled network. Batteries in a nested fill get their own test.
2. The revert also runs when a solve fails or is stopped. A save during a solve must not store the real rate.
3. An annual cost typed directly stays as typed; the PR body says so.
4. An unknown `annuity_rate_basis` is refused by name. Every way to a config has the rule and a test, including the `SolverConfig(**merged)` merges and `study/compile.py`. A partial save never turns "nominal" into "real" silently.
5. Saved template projects keep their sizes, and the mismatch is named beside the result. Check that `wacc_gate` does that today.
6. Owner's table, all nine templates through the app's own chain, before and after: sizes, total cost, NPV, hours of shortfall, unserved energy, goal reached or not. State the master sha; make it again on the master that is merged into; show other causes (OUTAGE-DATA-1, money year, battery rule) apart.
7. Equality test of the annual cost per MW between the plain solve, the sizing loop and the reliability investment, each through its real entry point, also with a frozen transformer.
8. Inflation 0: costs, objective, fingerprint and stored files byte-equal. A negative or unusable real rate is refused by name before the solve, not clamped.
9. Mutants: skip the conversion for overnight assets, for batteries, for the period weights; convert twice; drop the basis from the fingerprint.

GK A2 (10) handed over; the PR goes to its successor.

## Read so far on these points (code reading, no test yet)

- `library/reference_apply.py` writes no rate: its module text says `discount_rate` is left as it is. The only place that writes a pack rate to an asset is `pricing.price_from_pack`, called by the templates and by `adequacy/redundancy.py`.
- `diagnostics.py` annuitises at the asset's or project's nominal rate, so it needs the real one.
- `split_storage.pack_capital_costs` has no caller outside `tests/test_split_storage.py`.
- `island.cut_estimates` ranks candidates by the `capital_cost` column. For an asset priced by `overnight_cost` that column is 0, so it always ranks cheapest. This exists today at any rate.
- Configs built without `_solver_config_from_dict`: `routers/projects.py:2738`, `routers/simulation.py:821`, `1160`, `1249`, `services/study/compile.py:1129`.

## Order with other work

- Money year (branch `claude/money-year-2`): this PR goes first unless theirs is in review earlier. Overlap: `eh_ipp.py`, different rows. Their case figures for the hybrid plant are re-measured on top of this one.
- Projects already created from a template: the owner's choice (notice with a button, correct on opening, or release note only) is with the coordinator.

## Conditions of GK finance (2): GO WITH CONDITIONS, 22 December

A. Terminal value stays out of this PR. Pin that it still uses the nominal rate and does not move for a fixed design; correct the wording "the LP's annuity" in `remaining_life_terms`. File the change as its own issue for an owner decision.
B. `redundancy.py` leaves the asset's rate blank, so the project's applies; the annual cost it reports is the one the LP charges. The pack keeps its "real" label. Release note: redundancy figures change where the project's rate is not 7 %.
C. A dispatch PPA is deflated from the case's base year: indexed price(P) / (1 + inflation)^(P - base year); a one-period model gets factor 1, state that limit. Only the LP coefficient is deflated; settlement and the finance step stay nominal. Check `commercial/cost_rows.py`.

1. Guard the battery loop and the overnight fill against converting twice; test a nested fill and a report view inside a solve, with a battery and an asset with its own rate.
2. The converted rate never reaches a project file. Show whether a save, export or fingerprint can read the network during the fill; pin it.
3. `annuity_rate_basis` stays out of the solve's and the finance step's key (`assumptions_digest`) unless it is "real" with an inflation. Stored cases of all nine templates keep their keys.
4. `wacc_gate` keeps separate legs for rate and inflation; inflation is checked with `auto_discount_periods` off too. The old "nominal" basis with an inflation never reads as consistent.
5. A project on the old basis keeps its figures and its results name the mixed basis (a 25-year asset is charged 22 % too much at 7 % and 2 %).
6. The converted rate is checked for the project and each asset and refused by name with both inputs; inflation above the rate is decided explicitly; setting the rate and setting the inflation refuse alike.
7. After an edit, import or reference apply, a battery's stored annual cost equals what the LP charges.
8. File an issue for the CO2 path in 2020 money (about 13 % too low for base year 2027) and name it beside the table.
9. For each of the nine: template rules pass, limits and island rows hold, the grid study is compared before and after, every measured note and ledger figure is updated.
10. Whoever merges second of this and MONEY-YEAR takes the other's result as "before".

Owner's table also: sizes per purchase year, undiscounted investment, project NPV, IRR, equity NPV, the extra cost of keeping the old sizes at the real rate, and the solver tolerance beside each cost difference. Each new test of conditions 1 to 4 and 6 gets a mutant.

GK finance's figures to compare with (EUR m undiscounted, shipped -> real): hydrogen staged 74.45 -> 131.45, extra cost 8.2; concentrator 60.0 -> 74.9; ammonia 56.0 -> 63.8; microgrid staged 29.49 -> 29.49; data centre staged 12.62 -> 12.71; hydrogen hub wind 28.3 -> 34.5 MW, solar 55.9 -> 44.8 MW; single-year microgrid and data centre unchanged; hybrid plant not run.

## State of the code at the second hand-off (WIP `10f17e10`, not reviewable)

Design: `Rates(nominal, inflation).real(own)` in `periodized_costs.py`; `rates_in_force(cfg)` gives inflation 0 on the "nominal" basis; `rates_on(n, cfg)` is for code that may run inside a fill. `effective_discount_rate(own, Rates | float)`: `Rates` converts, a float is used as it is. A real rate below 0 is refused.

Written, all of `tests/test_real_rate.py` passes:

- The two failures from the first hand-off were the test network (no finite `p_nom_max`, so pre-flight refused it), not the code.
- Templates: `with_inflation` in `eh_templates.py` writes `inflation_rate` and `annuity_rate_basis: real` from the finance block, `eh_site` (the tenth) too. The basis must be written: an inflation without one loads as "nominal". Stored battery costs are at the real rate. The nine `solver_config.json` are regenerated, two new lines each.
- `rate_legs` / `wacc_gate`: the inflation leg counts with period discounting off too; new leg `annuity_basis`; `LpBasis.annuity_rate_basis`, in the case's hash only when it is "real" with an inflation. Four rows of `test_the_wacc_gate_states` now state inflation 0.02.
- `constant_money` deflates a dispatch contract in the objective and in `cost_rows.py`. The committed price frame, settlement and `gap.py` stay nominal (asked GK finance whether the gap table should name the difference).
- `redundancy.py`: asset rate blank, priced at the project's real rate (`price_from_pack(project_rate=)`).
- Callers: `network_crud`, asset costs route, bundle import, `ic_sensitivity`, campus library, STATCOM cost, edit card texts, hand calculation. `finance_case._assets` needs no change: it only detects a back-calculation.
- Refusals: PUT of rate or inflation, project load, and pre-flight per asset (`real_rate_unusable`). No tests of their own yet.

Not written: REAL-RATE-2 (below), screen texts, release note, the tests listed under the conditions that `test_real_rate.py` lacks (A2 1, 2, 4 every config route, 7; finance 1, 2, 3, 6, 7; the P0 pin on a stated `overnight_cost`; terminal value unchanged for a fixed design), the wording "the annuity the LP charged" in `replacements.py`, measured notes and ledger figures in the templates, mutants, the table, `mp-code-review`, prepush, PR.

Known gap: the Excel input workbook carries only the discount rate (`excel_workbook.SOLVER_KEYS`, layout in `gridspine/ingest/excel_layout.py`), so a project exported and imported again loses its inflation and is sized at 7 % real. Not decided.

Tests: 16 of 805 affected files had finished when the session ended, all passing (`affected-tests.txt`). The rest has not run on this code. Run them from a second worktree on a fixed commit, so work can go on beside it (about 15 s a file, 3 at a time).

Screen texts, places found: `frontend/src/pages/economics/RatesForm.tsx` 52 and 58 (say the inflation is only for the cross-period present value), `economics/rateWords.ts`, `SolverSettings.tsx` 1471, `api/types.ts` 234, `economics/AssetCostsTable.tsx` 57, `results/investment/InvestmentCaseView.tsx` 147. A project on the "nominal" basis has no control yet to switch to "real".

## Table for the owner: how to measure

`table/measure_template.py` is a pytest file: one template through the app's routes (create, solve, investment case). Run from `pypsa-gui/backend` of the checkout to measure, with that checkout on PYTHONPATH:

`TID=<template> OUT=<out.json> python -m pytest -q -p no:cacheprovider --rootdir=. <path>/measure_template.py`

"Before" is a checkout of master, "after" one of this branch. `KEEP=<before.json>` holds the old sizes, for the extra cost of keeping them at the real rate; not tried yet. `table/before/` holds single-year microgrid, data centre and H2 hub on master `05ac647b`; the first two have no unserved energy in them (measured before that was added), so run them again. About 15 s each; the staged ones not timed. The solver tolerance is not recorded yet: `solver_options` is empty except the concentrator's (`solver: ipm`), so it is HiGHS's default. Hours of shortfall and unserved energy per period are in the newer script version, not checked.

## REAL-RATE-2: what the code shows, plan, open answers

- Nothing stored says who set the rate: the change log lives in memory only, and `solver_config.json` holds plain numbers. A project never saved since creation has no `inflation_rate` key (the template's file is copied as it is); the first save, autosave included, writes 0. So 7 % and 0 in a saved project cannot be told apart from typed ones. No project store in the container, so nothing was counted.
- Owner question sent to the coordinator: correct it and let the person set it back for good (recommended), correct only never-saved projects, or ask with a button. No answer yet.
- Plan sent to GK finance (3) and GK app (8), no answer yet: one function corrects the files on disk before they are read, called from `load_project`, `activate_project` and `active_project.resolve_for_session`, not from `_hydrate_context_from_disk` (solve queue, studies). No write with view access, for a resident project, during a queued solve or study, or when the correction record is there. The record in `metadata.json` holds date, old and new values, is shown once and stops a second correction.
- Out of date: the run check compares a fingerprint that includes the solver settings, so a changed inflation should read out of date by itself, and the results come from `solve_snapshot` with that solve's own settings. Read in the code, not tested.
- UX (66) wants the one sentence shown on opening, and where old results read out of date, before any shots.

## Planning lead (5)'s answer, 22 December

- Overlaps they found (they checked #3060, #3066, #3068, #3072, #3090 and the P0 branch, not every open PR): #3060 (`claude/study-cost-lcoe-1222`) changes `services/solver/assumptions.py`; issue 24 changes `project_templates/eh_ipp.py`; `claude/sourced-outage-data` may change template files (not checked).
- P0 of the integrated design (`services/integrated_design/candidates.py`, branch `claude/integrated-design-p0`) reads `overnight_cost` from `periodized_capital_costs`. An asset that states it must return it unchanged by the rate: pin this with a test. For an asset with only a yearly cost it is worked back with the real rate, so it moves when the project has an inflation.
- The integrated design stores no template sizes in product code. Its hydrogen example is run again after this PR, and its staged baseline (issue 15) waits for it. Tell planning lead (5) when this is merged.

## Owner decision REAL-RATE-2, 22 December (relayed by the coordinator): correct when opened

The rate of a project made from a template is corrected when the project is opened. The old results stay visible, marked out of date; no saved figure changes until a new solve. This replaces the notice with a button. Points for the plan, which needs a GO from GK finance (2) and GK app (8), session_01G7qCumeGq5EUDx2y9Hu3m8:

- Correct only a rate the template set (7 % with inflation 0, unchanged by the user), never one a user typed. If the two cannot be told apart, that is a question to the coordinator.
- Say in the project what was changed, once, with the old and the new value.
- Opening with read access only must not write. A second open changes nothing.
- A project where a user set an inflation is not such a project: it keeps `annuity_rate_basis` "nominal".

Merge lead is now (6), session_01G7qCukWLJoRyh4nHLDzqTs. The successor of the money-year session makes contact.

## Owner decision REAL-RATE-3, 22 December (relayed by the coordinator): answers the open question above

- A saved template project that still has 7 % and inflation 0 is corrected when opened: the inflation goes to the 2 % of the project's own finance inputs, the 7 % stays.
- The project says so once, with old and new value. Anyone who sets it back is never corrected again.
- Only where the finance inputs still have the template's rate and inflation. Any other rate or inflation is never touched.
- REAL-RATE-2 stands for the rest. The words go to UX (66), session_01G7qCuo5vSsVxFTLKPHe9qg; what is stored and when goes to GK app (8). The plan GO of GK finance (3) and GK app (8) is still open.

Ids changed: planning lead (6) session_01G7qCukW1hawXxkvn3ud7Yq (wants the PR number and full head at review, and word when it is on master); money year session_01G7qCumUGZ4zL6LJjeS2T5S; second pass (15) session_01G7qCumFoxMknDZ4qG1YRyL.

## GK finance (3) on the REAL-RATE-2 plan, 22 December: GO WITH CONDITIONS (code read at `10f17e10`, nothing run)

The ten earlier conditions stand. GK app (8) rules on the opening path itself; no answer yet.

1. The shipped values come from a fixed table per template of what shipped before this PR, not from the live template (which now ships 0.02). If a template shipped different values over time, list each set.
2. The mark travels with the project: save as, copy, bundle export and import, restore. `_carried_settings` carries only `settings` and `template_id` today. Test: set back, copy, open the copy: unchanged.
3. Write the mark last; a repeated run after an interruption gives the same result. A half-corrected project (new rate, old battery cost) is never solved. Restoring a session never overwrites its unsaved edits.
4. One test per results reader that the old figure stays and reads out of date: headline and LCOE, investment case, business case, sensitivities, sizing comparison, grid study. A project without results gets no such message.
5. Say whether child projects of a study or sweep are corrected when opened. A study never compares cases solved at different rates without naming it.
6. Battery costs: compare, with a small stated tolerance, against the cost derived from the asset's own stored parts at the template's old rate.

Contract price: YES to deflating the objective and the cost rows only; the first modelled period is the right base year. The cost row says its amount is in money of the first modelled year. Tests on a two-period network with a dispatch contract and inflation: cost rows add up to the objective; the billing gap stays 0; nothing is deflated on the "nominal" basis; a network saved before this change gives the same cost rows as today.

Rate check: AGREED. Show that none of the nine templates reads unknown, and that unknown never reads as a pass. List the four changed test rows in the PR body.

Battery cost 15 % lower: PLAUSIBLE, not recomputed. Put the calculation for one battery in the PR body.

## GK app (8) on the REAL-RATE-2 plan, 22 December: GO WITH CONDITIONS, changed shape (master's code read, nothing run)

This replaces the plan above where they differ: correct in memory, then save; not files on disk before reading.

Answers:
- Who may write: local mode always. Otherwise `project_acl.project_role` is "edit" and nobody else holds the project lock (a free lock is fine). Nothing while `harness_locks.refuses` holds.
- Only `load_project` and `activate_project`, never `resolve_for_session`. State the gap in the PR: a session restored after a restart keeps the old rate until the project is opened again; say what the app calls on page load.
- Message: a field in the open response, like `library_issues` and `dropped_goal`, on both routes, only in the open that corrected; plus a change log entry. UX sees the sentence.

Shape:
1. Correct in memory under the `mutation_lock`, whether just read or already open: settings, battery costs and edit counter together, through the functions an ordinary edit uses. Check for a running or queued solve or study again inside the lock.
2. Then save with `_save_context`. With unsaved edits from before: do not save, the next ordinary save stores it. If the save fails the project still opens; choose what memory then holds and test it.
3. `_write_context` builds `metadata.json` from a fixed list: carry the record as `_carried_settings` does. Tests: save, Save As, Save a Copy, export and import.

Conditions:

4. Projects made after the fix carry the record or a stamp from birth, else a new one set to inflation 0 is "corrected" at the next open. Test.
5. Only the nine templates (`template_id`), values compared exactly. Say what happens to a scenario, a study's own fork (not corrected), a Save As copy, an imported bundle, and a saved version restored after the correction (old rate beside a record that says corrected).
6. No shown figure changes until a new solve, though battery annual costs change figures worked out on reading. Route tests: cost totals, cost breakdown, workbook, a report, investment case: same numbers, reading out of date.
7. Battery cost through the existing derivation, only where the stored value equals the template's.
8. Undo from before the correction restores both the battery cost and the inflation, or neither. Test.
9. Two opens at once, and a second open: corrected once, counter moved once.
10. Tests for viewer, other person's lock, free lock, own lock, local mode, running solve, queued solve, running study, harness run; refused cases leave files byte-equal and memory unchanged. One mutant per part.
11. `load_project` changes in #3055: build this part on master after batch #3079. A hand-made merge there goes back to GK app.
12. The saved 7 % and 0 waits for the owner: answered since, REAL-RATE-3 above.

Reviews at the head: GK app, Security, second pass, UX for the sentence. With the request: PR number, full sha, and per condition the code line and its test. If point 1 or 2 does not work out, go back to GK app before building another shape.

To settle with both reviewers: GK finance compares battery costs with a small stated tolerance (its 6), GK app says the values are compared exactly (5) and the battery cost "equals the template's" (7).

## UX (67)'s proposal for the notice, 22 December (session_01G7qCujmycTjSmrzEcewJDk, replaces UX (66))

"An app update set this project's inflation from 0 % to 2 %, the value in its finance inputs, so that sizing and finance count prices the same way. The discount rate stays 7 %. Results from before are out of date until you solve again." Button: "Set inflation back to 0 %".

- After the button: "Inflation is 0 % again. The app will not change it again."
- Third sentence only when the project has results. They stay visible; their out-of-date reason names the app update, from its own data field, never "the network changed" or "the inputs changed".
- Neutral notice, not red. Stays until closed or the button is pressed, never times out, not shown again at the next opening. Figures come from the project, not from fixed text.
- Pictures: the notice in Guided and Expert (one dark), after the button, one out-of-date result with its reason.

Sent back to UX as open: (a) GK app wants the message only in the response of the open that corrected, so a page reload before closing would lose it; (b) stored battery annual costs change too, the text does not say so; (c) the button has to put the battery costs back as well, and whether old results then read current again is not tested.

UX (67)'s answers to these three, 22 December:

- (a) The notice stays until the user closes it, so the project stores that it was closed: a reload that loses the notice also loses the button. If GK app does not allow that, the way back stands permanently beside the inflation field in the finance or solver settings, and the notice says where. GK app has not been asked yet.
- (b) After the first sentence, only when at least one battery changed: "The yearly cost of the batteries that still have the template's value was recalculated with it."
- (c) The button puts both back. Text after it: "Inflation is 0 % again, and the battery costs are as before. The app will not change them again." Without the battery part when none changed; nothing about results. Whether old results then read as current is for GK app: right only if every input is exactly as it was at that solve. Test it.

## State at the third hand-off, 22 December (replaces the "Not written" list above for PR A)

Two PRs. **PR A** is this branch. **PR B** (correcting a saved project when opened) starts on master after #3079.

Written since `10f17e10` (commit `f7cb3c0a` and the hand-off commit; prepush has not run on either):

- `sizing_loop_runner._prepare` passes the inflation to the commercial layer; without it the sizing loop did not deflate a dispatch contract. Found while testing A2's condition 7.
- `campus_electrical_service.run_island_study` solves without the cost fill, so it charged the nominal rate: `periodized_costs.make_rates_real` converts its throwaway network. The full fill is not used on purpose: it also scales costs to the modelled hours and would move results without an inflation (the 4-hour hand case).
- Terminal value: words only ("at the stated discount rate"); its test pins that it does not move.
- `tests/test_real_rate_paths.py`: config routes, refusals, battery create / edit / bundle import, P0 pin, copy of a filled network, sizing loop against project solve (transformer free and frozen), island study, two-period contract with gap 0, "nominal" basis, stored keys, terminal value. With `test_real_rate.py`, 65 tests passed.
- `test_bess_roles.py`: the smoothing battery's pinned annual cost is now 40911.93 (was 46750.59 at 7 %).
- Screen: `RatesForm.tsx` (UX's texts, "Sizing uses 4.90 %", the server's reason on a refusal, a button to the real rate for a project on the "nominal" basis), `inflationNotes` / `InflationNotes` in the investment case, the asset cost tooltip. 116 vitest tests and `tsc` pass. Solver settings show the two rates read-only without an explanation, so nothing was wrong there.

Copies made inside a fill: a spy on `pypsa.Network.copy` saw none in the two real-rate files besides the test's own. The second batch of files did not run (a wrong file name: `test_process_uc.py` does not exist, it is `test_process_uc_solve_path.py`), so A2's condition 1 still needs that run over the solve paths.

### Still to do for A

1. Birth mark (GK app's answer below), one test per path. `template_id` is first written at `routers/projects.py:2575` (`_finish_created_project`); saves carry it in `_carried_settings` (3036). `excel_workbook.py:512` and `services/study` forks also write metadata; not checked.
2. Excel workbook: GK GridSpine's five conditions below. GK finance has not answered whether it belongs in A, nor whether A may merge without B. My proposal to GK finance was yes to A alone, with the birth mark.
3. Measured notes and ledger figures in the templates (GK finance 9): `eh_staged_hubs.py` 256 and 791, `eh_ammonia.py` 301-307 and 334. The notes give sizes and gaps from 7 % real. Also check that ledger rows on the discount rate name the inflation.
4. Release note, mutants (A2 condition 9; GK finance 1 to 4 and 6), `mp-code-review`, the rest of the affected files, prepush, pictures for UX, PR body.
5. The table (below): only the ammonia template's extra cost is missing (its keep run). Solver tolerance (HiGHS default) and equity NPV beside it. Grid study before and after, template rules, limits and island rows (GK finance 9) not started.

UX must still see one deviation: their sentence 4 says results from before are out of date. They are not: the project keeps the "nominal" basis, so its results match its settings (GK finance condition 5). The notes in `RatesForm` and the investment case say that instead. They asked to be told.

### Affected tests

Run from a second worktree on `fdbe070b` (engine code of `10f17e10`), so without the changes above. `affected-tests.txt` holds the finished files. The one failure, `test_bess_roles.py`, was the old pinned cost; it passes on the new code.

### Table, measured on master `05ac647b` against engine code `10f17e10`

`python table/table.py <template> ...` prints it; `before`, `after` and `keep` (old sizes at the real rate) hold the figures, with NPVs and the rate check's legs. EUR m, investment undiscounted, NPV after tax at 7 %. Objectives before and after are not comparable (other rate); "extra" is keep minus after. No unserved energy and no hours of shortfall in eight templates; the hybrid plant's run records neither.

| Template | Investment before -> after | NPV before -> after | Extra cost of the old sizes |
|---|---|---|---|
| microgrid | 7.32 -> 7.32 | 1.65 -> 1.65 | 0.00 |
| data centre | 21.32 -> 21.32 | -17.78 -> -17.78 | 0.00 |
| hydrogen hub | 73.43 -> 79.56 | -1.84 -> -3.41 | 0.04 a year |
| microgrid staged | 29.49 -> 29.49 | 25.20 -> 25.41 | 0.05 |
| data centre staged | 12.62 -> 12.71 | -6.54 -> -6.55 | 0.01 |
| hydrogen staged | 74.45 -> 131.45 | -7.28 -> -9.96 | 8.22 |
| ammonia staged | 56.01 -> 63.81 | 40.95 -> 40.12 | not measured: pre-flight refused the run, reason not read |
| concentrator staged | 60.03 -> 74.90 | 41.53 -> 38.80 | 0.93 |
| hybrid plant | 122.24 -> 130.88 | 12.89 -> 8.81 | 0.06 a year |

The investments agree with GK finance's figures. The hybrid plant builds a 46.8 MW battery instead of 32.2 MW; wind and solar stay at 60 and 41.67 MW. For hydrogen the finance step's NPV falls although the sizing's own cost falls; the owner should see why (the two count different things: the terminal value still uses 7 %, issue 02). That explanation is a guess, not checked.

Battery check for the PR body, `bess_new` of the microgrid: 213,927.9 EUR/MW over 10 years plus 4 h x 189,861 EUR/MWh over 25 years gives 95,626 EUR/MW a year at 7 % and 80,929 at 4.902 %, 15 % less; the template stores 80,929.06.

### GK app (9), 22 December: answers to three questions (from session_01G7qCunYJvhGRMABTaQyFGh)

(8)'s 12 conditions stand except where 2 and 3 replace them.

1. Birth mark in A: yes, `"real_rate": {"born": true}` in `metadata.json`. Write it wherever `template_id` is first written (list the places in the PR body, chat tool included), for every template, `eh_site` too, never the mark without the template's inflation or the reverse. It must survive save, autosave, Save As, Save a Copy, a forced Save As over another project (the source's mark, not the target's), duplicate, a scenario made from the project, export and import, restoring a saved version: one test each, in A. An old project gets no mark from a save, a copy or an import; test that too. For B only a missing key means "old"; a mark of the wrong type or unreadable metadata means: do not correct. The PR body says that nothing reads it yet and why it ships now.
2. The notice stays until closed and that is stored; no permanent reset. It follows from the stored correction and `notice_closed`; the open responses carry it, and so does what the app calls on a page reload, which writes nothing. Closing writes only `real_rate` through `project_meta.update_key`: no network save, no edit counter, no lost sibling keys; test against a save running at the same moment. Closing needs edit rights and respects another person's lock; without them no button, and closing hides the notice only in that tab. Closed is for the whole project. A correction not saved yet lives in memory with its "closed" and goes out with the next save; test closing before that save. "Set inflation back to 0 %" is an ordinary settings change with all its refusals: in one step under the lock it sets the inflation, puts back only batteries that still have the corrected cost, and records it, so the project is never corrected again; offered only while the inflation still has the corrected value, checked again by the server. An inflation changed by hand after the correction stays. Old results: only the existing out-of-date check decides. New routes: run the route tests named in `review-gk.md`.
3. Battery costs: rate and inflation exactly; the annual cost against the cost derived from its own parts at the old rate, relative tolerance 1e-9. GK finance's answer is open; wait for it before coding. Tests: the exact value; one last-digit step away (corrected); 1e-6 away and a value rounded to cents (untouched); 0 and NaN (untouched, no error). A rounded cost a template once shipped goes into the fixed table and is compared exactly.

UX's words for B (with point 2):

- All put back: "Inflation is 0 % again, and the battery costs are as before. The app will not change them again." No battery had changed: without the battery part, ending "The app will not change it again."
- One edited since: "Inflation is 0 % again. The battery costs are as before, except for “bess_1”, which was edited since and keeps its cost. The app will not change them again." Several: "except for “A” and “B”, which were edited since and keep their costs"; five names, then "and N more".
- All edited since: "Inflation is 0 % again. The battery costs were edited since and stay as they are. The app will not change it again."
- View rights only, in place of the button: "Someone who can edit this project can set inflation back to 0 %." Another person holds the lock: the app's existing sentence for that lock.
- Refused: "Inflation was not set back: a solve is running. Try again when it has finished." Same form for a study or another editor; in the notice, warning colour, clears at the next try.
- "Results from before are out of date until you solve again." only while the out-of-date check says so. Inflation changed since: the notice stays, without the button.
- Pictures: Guided and Expert (one dark), view rights only, a refused button, after the button with one battery edited since.

### UX (67) on A, 22 December: GO with these done

Texts 1 and 2 (rates form) and 3 (investment case) are built. Pictures: the Rates form, the solver settings, line 3 and line 4, in Guided and Expert where the place differs, one dark.

### GK GridSpine (10) on the Excel workbook, 22 December: layout yes, five conditions

`FORMAT_VERSION` stays 1; an added settings row is safe (found by the hidden key in column D).

1. Always write the basis row. A workbook with an inflation other than 0 and no basis imports as "real" and the import report says so (`_solver_config_from_dict` would make it "nominal"). Any other basis text is refused by name, with a readable label.
2. `workbook_rate` returns the workbook's `Rates`; `prepare` derives priced rows from it. Test: an asset with investment parts has the same capital cost before export and after import, at 7 % and 2 %, for both bases.
3. The new row gets what `discount_rate` has: unit check, exact value (the branch `if key == "discount_rate"` in `excel_import.py`), and a refusal in `prepare`, before a project exists, when both leave no usable rate.
4. No row, or an empty cell: figures as today, and the import report says "The workbook states no inflation rate; 0 % is assumed." The export always writes the row, also for 0 %.
5. Update the `NOT_CARRIED` line and `SOLVER_KEYS`.

Tests beyond 2: round trip of a template, of a "nominal" project and of one without inflation, each with an equal solver config; a workbook written by master imports with unchanged figures and the note. They review the workbook part; send them the head.

### Order and ids

- Issue 24 (session_01G7qCuknoW1ccGz6VELiHve, `claude/one-connection-checks`, no PR yet) adds the field `physical_connection` to GRID_IMPORT and GRID_EXPORT in `eh_ipp.py`, no price or rate. Whoever lands second keeps both.
- Second pass: the brief names (16), session_01G7qCumiRrvodJQyEsPM9MB, who has been told. session_01G7qCujY1EzBBQPj3X8o9ft wrote that it is (17), replaces (12) and will review PR B. Ask the coordinator which one reviews A.

## Why the finance step's NPV falls (22 December, fourth session; replaces the guess under the table)

The two steps agree on the savings: for the hydrogen hub both see EUR 0.516 m a year more. At equal assumptions the finance step also finds the new sizes better before tax, by EUR 0.30 m. It then counts three things the sizing does not count, or counts differently. `table/bridge_h2_hub.py` rebuilds both hub NPVs before tax by hand (7.823 and 6.486, equal to the report); `table/variants.py` recalculates each template's own case with one difference switched off at a time (`table/variants.txt`). Change of the NPV, after minus before, EUR m:

| Template | NPV change after tax | sizing's view, before tax | battery cells wear out early | end value | solar ageing | tax |
|---|---|---|---|---|---|---|
| hydrogen hub | -1.57 | +0.30 | -1.40 | -0.19 | -0.05 | -0.23 |
| hydrogen staged | -2.68 | +6.50 | +0.00 | -2.78 | -0.77 | -5.64 |
| ammonia staged | -0.83 | +0.11 | +0.00 | -0.41 | -0.05 | -0.48 |
| concentrator staged | -2.72 | +0.75 | -2.03 | -0.65 | -0.18 | -0.61 |
| hybrid plant | -4.08 | +0.04 | -3.55 | -0.03 | -0.41 | -0.13 |
| data centre staged | -0.01 | +0.01 | -0.02 | -0.00 | -0.00 | +0.00 |

- Battery cells: the sizing gives them 25 years, the finance step the 7 to 12 years its wear count finds, and buys them again. Issue 05. A fault, older than this PR.
- End value: nominal rate on a cost in base-year money (issue 02). It credits too little for what is left of the added investment. A fault, already filed.
- Tax: the sizing's 7 % is before tax, the finance step's after tax (issue 06). No error, but nothing says so.
- Solar ageing 0.5 % a year is in the finance step only; small.

"Sizing's view" is the finance step's own cash with cells, end value and ageing as the sizing counts them, before tax. It is not the "extra cost" column of the table: that one is the sizing's objective.

## State at the fourth hand-off, 22 December (replaces the lists of the third for PR A)

No PR is open yet. prepush.sh has not run.

GK finance (3) settled: A merges without B; the birth mark and the Excel fix belong in A; 1e-9 is the tolerance for B; the causes above are agreed. A does not wait for issues 05 or 02, provided the owner sees the split before the merge and says yes. This goes first, above the table: "The hybrid plant's battery costs more than it earns, already today, because the sizing assumes its cells last 25 years and the finance step 7. This change makes that battery bigger until the next change corrects it." Two choices: merge A now with 05 next (recommended), or hold A until 05 is ready.

### Done in the fourth session

- Birth mark: `_real_rate_birth_mark` in `_finish_created_project` (the one place that first writes `template_id`, for the route and the chat hand-over), carried by `_carried_settings`. `tests/test_real_rate_birth_mark.py`: all nine templates and `eh_site`; save, Save As, Save a Copy, scenario, bundle, restored version, with and without the mark; both forced Save As directions; a mark of another type stays. The chat hand-over has no test of its own.
- Excel workbook, all five conditions of GK GridSpine: `tests/test_excel_workbook_rates.py`. The golden of `tests/gridspine/test_excel_workbook.py` was made again: a compare shows only the two added settings. Condition 1's unknown basis refuses the whole import.
- Measured notes at the real rate: both hydrogen hubs (island rows), staged microgrid, ammonia. The old ammonia note was wrong by a factor of 100: the 2030 gap of the binary check was 257 % (EUR 3.43 m), not 2.57 %; it is 383 % (EUR 3.49 m) now, on a running cost of EUR 0.9 m. The concentrator's comparison of window and year (an hour a solve) was not run again; its note says it is from 7 % real. The microgrid's island frequency check was not run again on the new sizes; the note says so.
- Rows that state the discount rate name the inflation and the real rate. Release note written.
- Copies made during a solve: one path so far, `process_uc._copy` for the binary check. It solves its copies without a fill, with sizes fixed, so nothing is converted twice. Seen in 40 files only.

### Left

1. Owner's table: per template IRR, equity NPV, hours of shortfall, goal reached, solver tolerance (the JSON files in `table/` hold part of it). Ammonia: why pre-flight refused the run with the old sizes, then run it or state the reason. Ammonia and the concentrator are solved at 1 % tolerance according to GK finance: say whether their NPV changes are larger than that.
2. Grid study before and after; template rules, limits and island rows (GK finance 9).
3. Mutants: only `periodized_costs.py` against `test_real_rate.py` was started (`mutants-partial.txt`). Lines 431, 129 and 130 should be killed by `test_real_rate_paths.py` (not run); 112, 440 and 443 look equivalent; 412 needs a look. Then `engine.py`, `lp_bindings.py`, `derive.py`, `solver_service.py`, `network_crud.py`, `redundancy.py`, `validation_service.py`, `excel_workbook.py`, `excel_import.py`.
4. Affected tests: 40 of 859 files finished on `6590ef4e`, 0 failed. The campus files take 2 to 9 minutes each, so the whole list does not fit in a session. CI's "GUI backend" runs the full suite in about 2 hours: open the PR and let it. The files that read the template metadata have to pass on the new head; only `test_energy_hub_templates.py` was run.
5. `mp-code-review`, prepush, pictures for UX, PR body (GK app: list where the mark is written, that nothing reads it yet and why it ships now).

`table/run_affected.py` and `copyspy.py` need their paths set by hand; `measure_notes.py` is `measure_template.py` with ISLAND_H, CELLS and RE.

Reviewers now: GK A2 (14) session_01G7qCukHXsgV2UEkGxhWdJd (conditions unchanged), GK finance (3), GK GridSpine (12) session_01G7qCujzn3gxLA6b6KvCYQb for the workbook, UX (67), second pass (16).

### Messages that arrived after the fourth hand-off, 22 December

UX (68), session_01G7qCujqkKtcD8jjoJiBoJm, replaces UX (67). Texts for PR A (read at `80db0e76`), not built yet. Both show only with an inflation above 0 %; for the investment case that is the inflation of the solve the results come from.

1. Rates form, beside the button "Take inflation out of the yearly costs", in place of today's text: "An app update changed how sizing counts inflation. This project still sizes without taking inflation out of the discount rate, so the yearly cost of each investment comes out higher than with the new way. To change that, use the button, then solve again."
2. Investment case, in place of the `annuity_basis` text: "These results were sized without taking inflation out of the discount rate, so the yearly cost of each investment is higher than with the way the app counts now. Change it beside the inflation rate, then solve again." Directly after it a link "Inflation rate >" that opens the Rates form at the inflation field, with Back to the investment case (the block's present link opens the finance inputs, where this cannot be changed).
3. The line for different inflation in sizing and finance keeps its words and its link "Finance inputs >". When both lines show, each has its own link.
4. Pictures: the Rates form with text and button; the solver settings; the line for different inflation; the investment case of an older project with text 2 and its link. Guided and Expert where the place differs, one dark, crops of at most 800 px. They want the PR number and full sha.

Issue 24 is now with session_01G7qCum1zGFAQA3HZmjbogh (`claude/one-connection-checks`): two lines in `eh_ipp.py` and a new `templateParity.generated.json`. Whoever lands second keeps both and regenerates that fixture. This branch changed template notes: check whether the fixture has to be regenerated here too.

Money year is now with session_01G7qCuj7yNRsgpdjcyBPvaQ (`claude/money-year-2`, stacked on #3066). Their table and hybrid plant pins are measured again after whichever lands first. "Out of date" is one shared mechanism, the investment case's existing key. PR A adds none; PR B extends that one.

Coordinator: the owner's table lists which part of each change comes from PR A and which from the cell life (the split above); issue 05 is the next PR; whether A waits for it is the owner's choice.

## mp-code-review, 22 December (two axes, on `003561d7`)

Fixed: an unknown `annuity_rate_basis`, or a rate pair without a usable real rate, is refused by name on load, snapshot restore and bundle import before anything is swapped (before: a crash after the swap; a bundle that imported but could not be reopened). A null basis reads as "names none". The commercial cost block states the money year of a deflated contract amount (`ppa_settlement_money_year`). The campus page names the inflation beside the rate. One `real_rate` function, one `basis_in_force`. "Finance inputs >" has Back. Internal ids out of two template notes.

Left, with reasons:
- `RatesForm.realRate` repeats the formula in the browser: it previews input that is not saved yet; the server still decides.
- The birth mark has no reader yet: PR B needs it on projects made from now on, and a later mark could not tell them apart (GK finance: it belongs in A).
- With inflation 0 a save writes one new key, `annuity_rate_basis: "real"`; fingerprints leave it out. For GK A2 to confirm (condition 8).
- The contract's money year is in the server's cost block only; the cost table shows no words for it. For GK finance.

Table: ammonia with the old sizes ran once the size bound was 1e-6 instead of a fixed 0 (pre-flight refuses a fixed 0): extra cost EUR 0.17 m on 124.6, below its 1 % tolerance.
