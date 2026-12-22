<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# MONEY-YEAR-2 / -3: hand-off of the fourth session, 2026-12-22

Read this first; `handoff.md` keeps the decisions, GK finance's conditions and the design. Where they differ, this one holds.
Branch `claude/money-year-2`, stacked on #3066's head `8b8ba0cf` (still open at the start of this session). No PR, no OK.

## Done in this session

- UX's last words (`money_text.py`): "so it is not converted to 2030 money", the "Currency year" refusal, one-asset tests of
  all three refusals. The opening words equal the form's labels.
- Tests of the currency warning in the printed report, the assistant's summary and the checked card.
- Two faults the shots showed on the Guided results of a plant without load (`hubDesign/cards/PlantResult.tsx`), fixed with tests:
  the currency warning was missing, and a refused case printed its raw code on both figures beside the checklist.
- The route test that failed once under load: the `run-evidence-*` watcher of the previous test reads the study up to 0.25 s after
  it ends and calls the seam the next test patched. Reproduced on demand on `8b8ba0cf` with `tools/slowwatch.py`, so it is not from
  this branch. An autouse fixture in `test_investment_case_campus_route.py` now joins those watchers; no assertion changed.
- The owner's table: `before-after.md`, with a grid study and all nine templates. The other eight keep every report field and the
  staleness key. It goes to the coordinator with the PR; nothing merges before the owner's word.
- Shots in `shots/`, sent to UX (67) `session_01G7qCujmycTjSmrzEcewJDk` for a first look. It handed over without opening them:
  UX (68) takes the first look, the coordinator has its id. UX (67) agreed to one refusal at a time, found both PlantResult fixes
  right from the description, and needs no more pictures.
- Release note `doc/release-notes.d/claude-money-year-2.md`.

## Tests

- Whole files passed after the last change that touches them: test_money_text, test_case_money_year (43), test_report_chapters,
  test_chat_tools_investment_case, test_investment_assurance, test_investment_case_campus_route (61); vitest PlantResult (32),
  chapters and InvestmentCaseView (61). `tsc` is clean on `003de463`.
- `affected-tests.txt`: 34 of 754 affected backend files ran at `928b805c`, all passed. The rest did not run. After that commit only
  the route test file changed in the backend. `tools/runall.py` runs the list with the finance files first and skips finished ones.
- NOT finished: `test_campus_electrical_service` and `test_ipp_finance_staleness_e2e` in full.
- Ruff on the changed files at `928b805c`: no finding the base does not have.

## Left to do

1. The two files above, then the other affected files, in the background. With 3 at a time beside other work, single campus files
   took up to 7 minutes; the whole list takes hours.
2. Mutants, base `8b8ba0cf`: `money_year.py` had 10 of 12 killed when stopped, none survived; `money_text.py` and
   `case_money.py` not started.
3. mp-code-review: both reviewers were started and stopped at the hand-off, no findings read. Spec: `29-money-year.md` on
   `origin/claude/reliability-network-spec`. Then `scripts/coord/prepush.sh` (never run on this branch).
4. UX (68)'s answer on the shots; send it the full sha when the PR is open.
5. When #3066 is on master: merge master, open the PR, send the coordinator the PR and `before-after.md`; reviews by GK finance (3)
   `session_01G7qCukRYaBRnYDkBFeoGDB` (wants the full head sha when CI is green), UX (68), second pass (16)
   `session_01G7qCumiRrvodJQyEsPM9MB`. All OKs and green CI: `ready for batch <full sha>` to Merge lead (6)
   `session_01G7qCukWLJoRyh4nHLDzqTs`. PR body: list the tests that pinned the old refusal (`handoff.md`, Design 8).
6. Agree the order on `eh_ipp.py` and one shared "out of date" mechanism with Interest rate (3), which has not written; the
   coordinator sends its id. Issue 24 is `session_01G7qCuknoW1ccGz6VELiHve`: its PR 1 (`claude/one-connection-checks`, not open yet) adds
   `physical_connection` to the links GRID_IMPORT and GRID_EXPORT in `eh_ipp.py`, no price or rate; whoever lands second keeps both. A new battery size moves the IPP pins and `before-after.md`: re-measure, do not carry over.
7. Then the small PR with #3066's three follow-ups (`handoff.md`, "After this PR").

## Tools (`tools/`; the paths in them point at the old scratch folder, change them)

- `measure.py` with `one.sh <tree> <label> <template>`: solve, case, grid study, JSON of the figures. `VARIANTS=1` adds the
  purchase-only and unconverted rows, `CLASS=afa_20` gives the switchgear a tax class (without one the after-tax NPV is not established).
- `setup.py 1`, restart the API, `setup.py 2`: the two demo projects. `shots.mjs gbp|gbpDark|six|noRate|year|grid`: run one group
  at a time, they share a session.
