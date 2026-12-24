Stacked on #3283 (the report, fc28a704da6ed0aea2ab217fa2122548278af835) and what it stands on. **Merge that first**; until then the diff against master shows its commits too. This PR's own part: `git diff fc28a704da6ed0aea2ab217fa2122548278af835...89ef990b54b5d5f279770331b5d8ed0471d23d47` (about 680 lines).

## Changes proposed in this Pull Request

The goal of an integrated design can be stored, with several targets at once, and one function reads it. **Not visible to users yet:** no page shows it, and nothing in the app calls the reader so far. The page is the next PR (5b).

- **One new solver-settings field, `design_goal`:** what is minimised, and the targets the user chose. `services/integrated_design/goal.py` has its form.
- **No goal has two values.** Hours of all load stay in `target_lole_h` and CO2 in `co2_limit_t_per_yr`; the list only says that they count.
- **The user's value always wins.** Without a stored list, the limits set today hold and the site's proposed targets stand beside them. A stored list is the whole goal. A limit the user set elsewhere that does not count is named with the reason (`Read.left_out`).
- **A target without meaning for the site is refused by name**, never shown as 0.
- **For the page:** an assumed value can be marked confirmed and stays assumed; a target can be off and keep its value; the make-up days have a source of their own.
- **A project saved before this opens unchanged.** The field moves no solve and no fingerprint of one. A stored design goes out of date when the goal changes, since its run pins every setting.
- **A damaged stored goal** is dropped on load and named, as the other goal fields are. `_json_finite` now also looks inside a nested value: one infinite number in there would have made the project impossible to open.

Products, proposed targets and the site come from `site_facts` (G1, part 1b, being built). Until then a caller passes them in as `goal.Offer`.

### Templates

| Template | Status |
|---|---|
| Data centre | works: 3 h/yr, assumed (test) |
| Data centre, staged | works: 3 h/yr in every period (test) |
| Microgrid | works for all load, 3 h/yr (test); the hospital's own target is missing until G1 1b |
| Microgrid, staged | as the microgrid |
| Hybrid plant | hours of load do not apply; missing: 97 % of failure-free delivery (G1 1b, judged with issue 16) |
| Hydrogen | missing: 99 % hydrogen (G1 1b, judged with issue 16) |
| Hydrogen, staged | as hydrogen |
| Ammonia, staged | missing: 99 % ammonia (G1 1b, judged with issue 16) |
| Concentrator, staged | works for load, 3 h/yr (test); missing: 99 % concentrate (G1 1b, issue 16) |

### Not in this PR

- **Energy not supplied as a share of the demand.** The contract has it in MWh/yr only; P0 agrees to add `eens_share`; GK A2 first rules which demand it is a share of.
- **Renewable and carbon-free share as targets.** The contract has no index for them, so they stay settings of the solve.
- **A project without a template and without a site type has no proposed hours**, as today.
- **The assistant's approval card cuts a nested value at 200 characters** (`harness/edit_card.py`, `_solver_preview`), so a change late in a list of targets shows no difference. The gap is older than this field, but this field reaches it easily. It has to be closed before the page is listed.

### Checks

All run on the pushed head:

- `scripts/coord/prepush.sh`: PASS, 0 skipped (ruff, tsc, the contract tests, mapped frontend tests). The mapped backend tests and the random-order run were cut off at 600 s with no failure so far, so CI has to cover them.
- Run in full besides: all `test_integrated_design_*`, the report chapter and the Word writer, the reliability goal, the business-case routes, solver-config parity, the settings catalogue, the study-chain basis, run separability, the finance fingerprint, and both audits (`test_packaging_requirements.py`, `test_hourly_assumption_audit.py`): all pass.
- Mutation run on `goal.py`: 108 planted errors, 105 caught; the 3 left were exact upper limits and have a test now. The reasons of `left_out` came after it, with 3 more planted by hand, all caught.
- Two tests for the report that second pass suggested on #3283; each fails without its guard.
- My own two-part review (standards, spec) found, among others: saving only what is minimised wiped the default goal, a limit set elsewhere was ignored in silence, and the infinite number above. All fixed and tested.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [ ] A release note is added as a new file under `doc/release-notes.d/`. (None: nothing is visible to users yet. The PR that lists the page has it.)
- [ ] The description is human-written and any AI-generated content is marked. (Written by Claude.)

Session: session_01G7qCunx2hNyejGpc4bR1LY

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunx2hNyejGpc4bR1LY
