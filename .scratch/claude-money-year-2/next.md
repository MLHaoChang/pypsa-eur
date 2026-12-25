<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# MONEY-YEAR-2 / -3: state of 2026-12-22, evening

**2026-12-24: merged on the contract chain (#3195 @ `09ead7f1`) and measured again; `before-after.md` holds the new figures. The
battery's tests moved to `test_case_money_year_battery.py`, because the hybrid plant builds no battery now.**

Read this first; `handoff.md` keeps the decisions, GK finance's conditions and the design. Where they differ, this one holds.
Branch `claude/money-year-2`, stacked on #3066's head `8b8ba0cf` (still open). No PR, no OK.

## Done

- UX's words, the currency warning on every surface, the two PlantResult faults, the campus route test, the owner's table
  (`before-after.md`) and the shots (`shots/`): see the commits. UX (68) has looked at the shots.
- mp-code-review on both axes; its findings are fixed.
- Mutants, base `8b8ba0cf`: `money_year.py` 12 killed of 12. `money_text.py` 41 of 44: one changes nothing (`:39` `<` to `<=`),
  the code of the other two (`:39` `v and`, `:127` `list(due)`) is gone since `301f6f03`. `case_money.py`: all 222 run (142, then the rest):
  194 killed, 28 survived. 17 of those have a test since; each was tried again by hand. Eleven are left and change nothing:
  `:260 up.why != _DUE` (the factor is then 1); `:257` (3), `:274` (1) and `:299` (4), since a `fom:<component>:<name>` id belongs to
  one upkeep line only and a line without an amount gives no record; `:175` (no derived field is asked for); `:76` (a missing source
  matches no pack either way).
- `test_engine_facade_frozen` and `test_report_no_verdict` failed on this branch and are fixed.

## Tests

- `affected-tests.txt`: all 754 affected backend files, one process each: 749 pass, 5 fail; `test_report_no_verdict` and
  `test_engine_facade_frozen` pass since their fix. Failures that master has too:
  `test_campus_psse_declared_plant`, `test_workflow_provider_parity` (2), `test_edit_card_records` (circular import).
- At `ca16f206`: test_case_money_year (74), test_ipp_finance_staleness_e2e (6), test_engine_facade_frozen (99),
  test_report_no_verdict (14), test_finance_case_upfront_parts (33), test_finance_case_extra_assets (60),
  test_finance_export_xlsx (8), all passed.
- `scripts/coord/prepush.sh` last ran at `e9b9157b`: run it again on the merged head.

## Left to do

1. When #3066 is on master: merge master, measure all nine templates again, run prepush, open the PR, send the coordinator the PR
   and `before-after.md`. Nothing merges before the owner has seen the table; it assumes a 20-year tax class for the switchgear.
2. Reviews: GK finance (3) `session_01G7qCukRYaBRnYDkBFeoGDB` (wants the full head sha when CI is green), UX (68)
   `session_01G7qCujqkKtcD8jjoJiBoJm`, second pass (18) `session_01G7qCuo2Nt1LAKgWndJ6jns`. All OKs and green CI:
   `ready for batch <full sha>` to Merge lead (7) `session_01G7qCujeeqpxzhbrTjaevGt`.
3. PR body: the tests that pinned the old refusal (`handoff.md`, Design 8); that the list of six in guided-six and expert-six is test
   data; the surviving mutant; what is left as it is (a grid line can say "converts" when the currency year is after the base year,
   the key also moves for a candidate that is not built, costs without a year are named only beside others).
4. `eh_ipp.py`: issue 24 adds `physical_connection` to the links GRID_IMPORT and GRID_EXPORT; whoever lands second keeps both. #3116
   (interest rate) changes the battery size: measure the hybrid plant again after whichever lands first, and share one "out of date"
   mechanism.
5. Then the small PR with #3066's three follow-ups (`handoff.md`, "After this PR").

## Tools (`tools/`; the paths in them point at the old scratch folder, change them)

- `measure.py` with `one.sh <tree> <label> <template>`: solve, case, grid study, JSON of the figures. `VARIANTS=1` adds the
  purchase-only and unconverted rows, `CLASS=afa_20` gives the switchgear a tax class (without one the after-tax NPV is not established).
- `setup.py 1`, restart the API, `setup.py 2`: the two demo projects. `shots.mjs gbp|gbpDark|six|noRate|year|grid`: run one group
  at a time, they share a session.
