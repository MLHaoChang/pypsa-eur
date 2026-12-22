Issues: `.scratch/engine-check-2026-12-22/issues/e8-01` to `e8-04`.

## Changes proposed in this Pull Request

The design-intent comparison showed a cost without the transformer. Once the sizing loop fixed the transformer at a library size, the link was no longer extendable, so its annual cost left the objective and its investment left the capex budget. On the 24 h test campus the table showed **68,090,177 EUR a year for a plan that costs 80,590,177**.

- **Cost and budget (E8-01, E8-02).** The loop now holds the transformer by equal bounds and leaves it extendable, with its `p_nom` as entered. A plan at 123 % of its capex budget used to read "converged"; it now fails.
- **Rounded size not in the cost (E8-03).** A run that converges in the round that fixes the size now says so under the cost. With a capex budget and the reduced year off, one more solve at the library size decides the verdict.
- **Transformer column (E8-04).** It is filled whatever the link is called.
- **Sizes.** The loop chooses only sizes the link's own limits allow, or what already stands there. A transformer whose size the user fixed is never resized; the result says so and names an assumed rating.
- **Old picks.** A control-settings sheet picked from an older comparison reads out of date, with its own reason, where the new rule can give another result.
- **Table.** The loop's notes, a cost note and the grid code's warnings each show once, in their own place. Before, any loop note showed as "Grid-code warning". A failed transformer check shows its reason.

### Beyond the reviewed conditions

- New refusal: when none of the entered transformer sizes fits the link, the comparison does not start. The form shows the sentence with a link to the "Transformer sizes" field; a test goes through the route.
- An old pick reads "unknown" instead of "fresh" when its link cannot be read, its network has changed, the network file is being written at that moment, or its stored row is damaged.
- An old pick also reads out of date when the capacity already there covers the need and is smaller than the picked size.
- A connection schedule is now read against a set capacity (`p_nom_set`). Before, the run could converge above the schedule.

### Who reads the link's size in the loop, and what they read now

"Same" means the same path as in round 1, before the size is fixed.

| Reader | Before, once fixed | Now, once fixed |
|---|---|---|
| Objective, capex budget (`objective._wrap_with_capex_budget`) | not counted | counted, above the entered `p_nom` |
| Connection schedule (`apply_energization`) | the fixed size, written to `p_nom` | the fixed size, passed in as `sizes` |
| PQ rows (`pcs_statcom._check`) | `p_nom` | `p_nom_max`, the same value |
| Sizing cuts, import cap | link flow | link flow |
| Reserve margin (`import_link_extendable`) | refused in round 1 | same; no new refusal |
| Contingency dispatch, grid-import link | `p_nom` | the size variable, held at the same value |
| Connection agreement | refused by the loop | refused by the loop |
| Firm power, operating reserve, island rows | generators and storage only | same |
| Forward checks: transformer, PQ | fixed size, resized tags | same values |
| BESS table, control-settings sheet | stores and chargers only | same |
| Solved size on the row (`_sizes`) | `p_nom` | `p_nom_opt` |
| Chain feedback `capacities()` | transformer missing | transformer included at 125 MVA, so the RAM check gets it |

### Existing tests changed

- `test_the_project_capex_budget_binds_inside_the_loop`: its budget now comes from a plan that holds the 125 MVA transformer, and the same amount is shown to be enough.
- Three test doubles take the new optional argument (`energize`, `blocking_prepare`, `boom`).
- The intent-table result files its library size under the link's name, and the row and listing tests list the new keys (`cost_rule`, `cost_note`, `loop_warnings`, `grid_code_warnings`, `state_reason`).

### Tested

@@TESTED@@

### Not in this PR

- Trying the next smaller transformer and keeping the cheaper one (E8-05) is a later PR.
- Two issues found on the way are filed with numbers and are fixed in the next PR: the import-cap lever leaves out an extendable link's capital cost (E8-11), and a connection schedule does not limit an extendable link (E8-12). E8-11 changes no figure of this loop, which never uses the lever. E8-12 can: on a project with a connection schedule on an extendable link, the rounds before the size is fixed can import above the schedule, so the chosen transformer can be larger than needed. The full-year solve, on by default, holds the schedule; with the reduced year off, a run that converges before the size is fixed does not.
- With the reduced year off and no capex budget, the cost still holds the unrounded size; the result says so.

Shots: `.scratch/engine-check-2026-12-22/shots/`.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked.

This description is AI-generated.

Session: session_01G7qCumxzT1RA68RwHEMcD6

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCumxzT1RA68RwHEMcD6
