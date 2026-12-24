Stacked on #3144 (site facts, 4b80e7d7b05906df31f9d77dc9fe0048abb8a3f2). **Merge that first**; until then the diff against master shows its commits too. This PR's own part: `git diff 4b80e7d7b05906df31f9d77dc9fe0048abb8a3f2...fb3fa1ddb952ad0844f6e997d9461ae80708029e` (731 lines, half of them tests).

## Changes proposed in this Pull Request

G1 part 1b: `services/site_facts.py` now also says what a site delivers besides power and which reliability goals the app proposes for it. **No engine and no page reads it yet, so no result changes.** The first reader is the goal page (#3313), in a small PR of its own.

- **`products(marker, n)`:** what the site delivers, with the contracted amount in a year, for each period where there are several. The amount is that of the product's Load in the network; name, unit and "a store may bridge" come from the `site` block.
- **`proposed_targets(marker, n)`:** the goals the app proposes. All are assumptions; a goal the user sets wins (`reliability_goal.effective_goal`). The 3 h/yr for all load is not stated here a second time: the site type has it.
- **`subjects(marker, n)`:** what a goal of this site can be about. Only what is known to be there.
- **`site(marker, n)`:** the site as the integrated design's records name it, or None when its grid is not known or changes.
- **`Product.contract_by_period`** in `contracts.py`, optional, as agreed with P0 and the planning lead. `SCHEMA_VERSION` is 5.
- **The nine templates** state products and goals in their `site` block. An older project reads each missing fact from its template.

### Templates

Read from the built networks, not solved:

| Template | Product and contract a year | Goal proposed here |
|---|---|---|
| Data centre | none | none; the site type has 3 h/yr for all load |
| Data centre, staged | none | the same |
| Microgrid | none | critical load (hospital) 3 h/yr |
| Microgrid, staged | none | the same |
| Hybrid plant | none; it exports | 97 % of the failure-free export |
| Hydrogen | hydrogen 219,000 MWh | 99 % of the contract |
| Hydrogen, staged | 87,600 / 157,680 / 219,000 MWh (2027 / 2030 / 2035) | 99 % of the contract |
| Ammonia, staged | 94,280 / 188,559 / 282,838 MWh (2027 / 2030 / 2035) | 99 % of the contract |
| Concentrator, staged | concentrate 132,226 t (2027) | 99 % of the contract; the site type has 3 h/yr for all load |

This is the table of issue 03, confirmed by the planning lead. The critical load's 3 h/yr is proposed for the microgrids only: elsewhere it would stand, ticked, beside a looser goal the user had set for all load.

### Please check

- **GK A2:** the goals per template, and when a product or a goal is left out: a load without an amount in a period, on an electric bus, in another unit than its bus, or a placeholder of a project with its own years (`growth_inputs` not set). An unknown grid gives no export goal.
- **GK app:** an older project falls back fact by fact; a damaged block raises nothing.
- **P0:** `contract_by_period` and the schema version.

### Not in this PR

- **The reason why a product is left out** reaches the log only, not the caller. It comes with the page that shows it.
- **Heat as a subject:** nothing states yet which load is one.
- **A digest of the facts for a stored result** (GK app's condition 5): it comes with the first stored result that uses a fact.
- **Closing the tie of a microgrid makes the site "connected".** This belongs in the list of what the user sees changed (GK A2), with the first reader.
- **Ammonia is in MWh, not tonnes,** as its bus counts it.
- **The concentrate's amount is about 0.06 % high:** it is scaled up from 1,030 modelled hours.
- **A stricter proposed goal beside the user's own looser one:** the page must not tick it (planning lead). That is a rule for the PR that connects the page; it matters for the microgrids.

### Checks

Run locally on the pushed head:

- `scripts/coord/prepush.sh`: PASS, 0 skipped. Its mapped backend tests are cut off at 600 s, so they ran in full besides:
- **All 106 backend test files that this PR's own change affects pass** on fb3fa1ddb952ad0844f6e997d9461ae80708029e (`scripts/coord/affected-tests.py --base 4b80e7d7b05906df31f9d77dc9fe0048abb8a3f2`). So does `test_energy_hub_templates_e2e.py`, on the same head. The PR lands through a batch, whose full run is its CI.
- In full besides: site facts, the template names guard, `test_integrated_design_*` for contracts, words and routes, the report chapter, the staged ammonia example, `not_via_chat`, and both audits (`test_packaging_requirements.py`, `test_hourly_assumption_audit.py`).
- Mutation run on the new lines of `site_facts.py`: 101 planted errors, 94 caught. Of the 7 left, one has a test now, four were checks that changed nothing or missed a case and are gone or replaced, and two make no difference (`grids <= set(C.GRIDS)`, and the early return for a network with scenarios, where no product would be found anyway). The run was before the last commits.
- My own two-part review (standards, spec) found, among others: a damaged goal row raised, a placeholder counted as a contract, and an export goal on an unknown grid. All fixed and tested.
- **Expected red until the batch below has its fix:** `test_queued_solve_keeps_project_state.py`, red on `claude/batch-1222-45` itself.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked. (Written by Claude.)

Session: session_01G7qCunx2hNyejGpc4bR1LY

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunx2hNyejGpc4bR1LY
