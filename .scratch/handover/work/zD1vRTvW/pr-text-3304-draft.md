E8-36 and E4-44, both rank A. Holds master of batch 84 (01dbd662), merged once. Engine revision 20.

## Changes proposed in this Pull Request

Two adequacy results depended on the size of the site, because they were calculated in fixed MW. Both are now the same at every size.

Four equal units, the first out 30 % of the time, the others 10 %, under a load that scales with them. Each row must be the same. The reference is every outage state, enumerated.

| Unit | Loss of load, before | after | exact | Firm credit, before | after | exact |
|---|---|---|---|---|---|---|
| 0.1 MW | 117.7 h | 8.60 h | 8.60 h | 100 % | 69.3 % | 69.3 % |
| 0.5 MW | 43.1 h | 8.60 h | 8.60 h | 100 % | 69.3 % | 69.3 % |
| 1.5 MW | 18.7 h | 8.60 h | 8.60 h | 75 % | 69.3 % | 69.3 % |
| 5 MW | 8.60 h | 8.60 h | 8.60 h | 75 % | 69.3 % | 69.3 % |
| 50 MW | 8.60 h | 8.60 h | 8.60 h | 69.5 % | 69.3 % | 69.3 % |

### What is new since the last approved head (9a4504ce)

Master's outage table changed under this PR (E4-56: a plant of several units, a list of steps, an hourly sum for many profiled units). The table here is rebuilt on master's structure, to the plan the engine gatekeeper agreed (conditions B1 to B9, recorded in the E4-44 issue file).

- **One list of steps.** Master's eight steps (1 MW down to 0.01 MW) plus 0.005, 0.002 and 0.001 MW. The table takes the widest step on which every size lies, and every number of a plant's units. Then it is exact.
- **Sizes that fit no step**, as a solve finds them, are kept as they are: every capacity the fleet can have is a state of its own. A plant of several units takes part with each of its levels.
- **Beyond the limits** (2,000,000 states, or 1,000,000,000 steps of work for the fleet's tables: about half a minute, which the page's route spends holding the project's lock) the table takes the finest step that master's length limit of 1,000,000 steps allows. A state is then off by less than one step per unit that does not fit, so the result lies between the table's results at the load lowered and raised by that much. Both ends are calculated and named in the note. On a million steps they lie a few kW apart.
- **The work limit** answers the Security check's NOT OK: a fleet of many kinds of unit stays below the limit on states and still costs units x kinds x states. The table without a unit is now built once per kind (size and outage rate), not once per unit.
- **Many profiled units** (master's hourly sum) read a table on a grid. A fleet that needs the sum gets such a table, with the same bounds.
- **Nothing decides on this table.** I looked for a verdict or a firm credit taken from it: there is none. It feeds the failure-mode rows and the outage panel. So condition B2 comes down to the note that names the step and both ends.

**Firm credit (E8-36, `elcc.py`).** Unchanged since the approved head: the search stops at 0.1 % of the asset's size, at the upper end of the bracket, which is proven to restore the reliability.

**Import (`mc_zonal.py`).** The import metric's step is at most 1/64 of the import. Master already says on the page when the import is rounded down and by how much ("counted in whole steps of x MW, rounded down, so the shortfall can be too high"). A hand case now tests the direction and the size.

**Older results.** Revision 20. A study that holds an outage table from before it reads out of date, unless its network proves that every size is a fixed whole number of MW and that it has no Link. A fleet of whole MW reads as before: two such fleets are pinned by a hash of their figures computed on master. None of the nine examples is spared, since each has a Link.

### The nine examples, before and after

TEMPLATE-TABLE

### Sentences on the page

- Unchanged from the approved head: the note under the outage panel for a table that is not exact, and the banner "An app update corrected the reliability calculation after this study ran, so some of its figures may be wrong: the verdict, the expected shortfall or the risks. Run the study again to refresh."
- The failure-mode table of a stored study shows that banner's reason too (it showed only the edit reason).

### Callers (condition B7)

`build_copt` with a step of its own: none outside `copt.py`. `mixture_hourly`: none outside `copt.py`. `screening_analysis`: the study (`eh_stages._screen`). `build_copt` without a step: `mc_zonal._grid_surfaces`. #3547, not on master yet, passes a step of 0.1 MW from its board faults: to check when it lands.

### Changed tests of master

- `tests/test_reliability_engine_revision.py`: the row of revision 20.
- `frontend/src/utils/correctedStudy.test.ts`, `correctedStudy.stages.test.ts`, `pages/hubDesign/cards/ResultsCard.test.tsx`: the banner's sentence.
- `tests/test_adequacy_copt_cost.py` (F2c2, F2d): one table per kind of unit.
- `tests/test_adequacy_plant_units.py` (the step of one unit of 36.67 MW is 0.01 MW now, and the finest step is 0.001 MW).
- `tests/test_adequacy_copt_site.py` (seven cases): they pinned the import's step of 1 MW. An import of 12.5 MW is exact now (step 0.1 MW); the cases that must round use sizes that fit no step.

### Left out, and what it leaves open

- The assistant's independent recalculation of the table (`copt-screening`) still covers fleets of whole MW only, and says so for others.
- The firm credit still carries the Monte Carlo's sampling error, about 1 % of the size here. The page shows none.
- No mutation run on the new lines.

### Checks

CHECKS

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked.

Session: session_01G7qCukYsqu9y1jzD1vRTvW

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCukYsqu9y1jzD1vRTvW
