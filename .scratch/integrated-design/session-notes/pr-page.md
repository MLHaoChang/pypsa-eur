Stacked on #3300 (the stored goal, 89ef990b54b5d5f279770331b5d8ed0471d23d47) and what it stands on. **Merge that first**; until then the diff against master shows its commits too. This PR's own part: `git diff 89ef990b54b5d5f279770331b5d8ed0471d23d47...99ab02338e898c3ab5c1f6bbe9e7d3aa9625f146` (about 2,900 lines, half of them tests, and two generated fixtures and pictures besides). It is longer than planned because of the reviewers' conditions on #3300, listed below.

## Changes proposed in this Pull Request

The page where the goal of an integrated design is set. **Not visible to users yet:** it is mounted nowhere until a design can be run.

- **Five parts:** cost, reliability, sustainability, limits, values still assumed. Guided shows one at a time, Expert all at once, from the same component, so the same goal has the same sentence in both.
- **The goal in one sentence**, kept up to date while the user types. It comes from `words.goal_sentence`, the same function as on the result page and in the report.
- **Every row, error and the change to store come from the backend** (`services/integrated_design/goal_page.py`): `GET …/integrated-design/goal` for the page, `POST …/integrated-design/goal/check` for the page with what was typed. The check stores nothing; saving goes through the existing `PUT /simulation/solver_config`.
- **Proposals are prefilled with their source** and can be confirmed one by one or all together. A confirmed value stays assumed. Without a proposal the row says so.
- **A wrong value blocks the save and says why**, beside the field and beside the button.
- **Limits the goal does not hold** (carbon-free share, renewable share, CO₂ price, budget, grid connection) are shown with their value and a link to their place.
- **Two changes to #3300's `goal.py`:** the make-up days can be confirmed too (`make_up_confirmed`), and a proposal for a limit that has a setting (3 h/yr) counts as a proposal, instead of refusing the goal for want of a value.

- **The assistant's approval card** shows every value of the goal that changes, one row each (`goal_card.py`). It cut the list of targets at 200 characters, so a change late in it was not seen. This was GK app's condition on #3300.
- **A damaged goal with half a character in it** no longer stops the project from opening (GK app's remark on #3300; `site_archetype` had the same gap).

- **GK A2's three asks on #3300:** a share of the failure-free amount above 2 is refused (99 typed for 99 %), so are more than 8,760 h a year, and the amount not delivered is stored with its unit and refused once the contract has another one.

### Pictures

| Guided | Expert |
|---|---|
| ![Microgrid](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/99ab02338e898c3ab5c1f6bbe9e7d3aa9625f146/.scratch/integrated-design/shots-goal/goal-light-guided-eh_microgrid-reliability.small.png) | ![Concentrator, staged](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/99ab02338e898c3ab5c1f6bbe9e7d3aa9625f146/.scratch/integrated-design/shots-goal/goal-light-expert-eh_concentrator_staged.small.png) |
| ![Hybrid](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/99ab02338e898c3ab5c1f6bbe9e7d3aa9625f146/.scratch/integrated-design/shots-goal/goal-light-guided-eh_ipp_hybrid-reliability.small.png) | ![A wrong value](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/99ab02338e898c3ab5c1f6bbe9e7d3aa9625f146/.scratch/integrated-design/shots-goal/goal-light-expert-too_much.small.png) |
| **An error in another part** | **The assistant's approval card** |
| ![An error in another part](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/99ab02338e898c3ab5c1f6bbe9e7d3aa9625f146/.scratch/integrated-design/shots-goal/goal-light-guided-too_much-cost.small.png) | ![The approval card](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/99ab02338e898c3ab5c1f6bbe9e7d3aa9625f146/.scratch/integrated-design/shots-goal/goal-light-guided-card.small.png) |

Sixteen in all, with dark and a narrow window, in `.scratch/integrated-design/shots-goal/`. They are drawn from the fixture the backend writes, not from a running project.

### Templates

The page is right for all nine (test: each template's proposed goal reads as in its example result, is confirmed, stored and read back the same). What a real project gets today is less, because products and proposed targets come from `site_facts` (G1, part 1b, not there yet):

| Template | Goal on the page once G1 1b is in | In a real project today |
|---|---|---|
| Data centre | critical load at most 3 h/yr | all load only, typed or from the site type; critical load missing |
| Data centre, staged | the same, in every period | as the data centre |
| Microgrid | all load 20 h/yr, critical load 3 h/yr | all load only; critical load missing |
| Microgrid, staged | the same, in every period | as the microgrid |
| Hybrid plant | 97 % of failure-free export; hours of load do not apply | CO₂ only; export missing |
| Hydrogen | 99 % of the contract, made up within 30 days | load and CO₂ only; hydrogen missing |
| Hydrogen, staged | the same, in every period | as hydrogen |
| Ammonia, staged | 99 % of the contract, in every period | load and CO₂ only; ammonia missing |
| Concentrator, staged | 99 % of the contract, critical load 3 h/yr, in every period | all load only; concentrate and critical load missing |

### Not in this PR

- **Lifetime cost** is shown as not available yet: the run can only search for the lowest investment.
- **Single interruptions** are shown as not available yet: the outage simulation does not count them.
- **Energy not supplied** is in MWh a year; as a share it follows with `eens_share` (P0), by GK A2's ruling on #3300.
- **The site type is linked, not named**, beside a value that it decides. The name comes with `site_facts`.
- **No unsaved-changes warning** when the user leaves the page. It belongs to the PR that mounts it.

### Checks

All run on the pushed head:

- `scripts/coord/prepush.sh`: PASS, 0 skipped (ruff, tsc, the contract tests, route parity, control matrix, mapped frontend tests). The mapped backend tests and the random-order run were cut off at 600 s with no failure so far, so they ran in full besides: **all 317 backend test files that this PR's own change affects pass** on 665168c6b537e2d391f94118b5b37929d42152c8 (since then only one label and the pictures changed; the goal page's and card's tests, both audits and `prepush.sh` pass on 99ab02338e898c3ab5c1f6bbe9e7d3aa9625f146, and so does `uiCopyGuard.test.ts`, which CI had found red) (`scripts/coord/affected-tests.py --base 89ef990b54b5d5f279770331b5d8ed0471d23d47`), `test_harness_engine_loops.py` among them; so does `test_run_profile_microgrid.py`. The PR lands through a batch, whose full run is its CI.
- Run in full besides: all `test_integrated_design_*`, the edit cards, the report chapter and the Word writer, the reliability goal, route parity, `not_via_chat`, solver-config parity, and both audits (`test_packaging_requirements.py`, `test_hourly_assumption_audit.py`): all pass.
- Mutation run on `goal_page.py`: 284 planted errors, 277 caught; on `goal_card.py`: 23 of 23. Of the 7 left, two have a test now; the others change nothing a user sees (an exact upper limit of 1e15, empty prices, a field typed again unchanged, a config key read no more). It ran on 16ef629f. Again on 03102c64: `goal_page.py` 350 of 358, `goal_card.py` 33 of 33. Of the 8 left, four get a test in the next PR, which connects this page to the site facts (a CO₂ limit of 0, a planning year outside 1 to 9999; both work); the others change nothing a user sees.
- **Expected red here until batch 11 is on master:** "GUI owner journeys (browser)", `ctx.open is not iterable`. The cause and its existing fix are explained on #3283.
- **After the first review** (Security, GK app, second pass, UX): saved settings of the wrong kind count as not set and are named; half a character is refused with a 422 on every route (`main.py`); a wrong number in a goal that is off no longer removes the project's limit; the check stands in the tables of what a viewer and a lock allow; UX's eight changes.
- My own two-part review (standards, spec) found, among others: a proposed 3 h/yr blocked every save, the make-up days shown could differ from those stored, and "Nothing new to save" while a check was pending. All fixed and tested. Afterwards 18,000 random edits of random goals: what is stored reads back as the sentence said, every time (scratch test, not in the PR).

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [ ] A release note is added as a new file under `doc/release-notes.d/`. (None: nothing is visible to users yet. The PR that lists the page has it.)
- [ ] The description is human-written and any AI-generated content is marked. (Written by Claude.)

Session: session_01G7qCunx2hNyejGpc4bR1LY

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunx2hNyejGpc4bR1LY
