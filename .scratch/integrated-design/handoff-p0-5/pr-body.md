<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

## Changes proposed in this Pull Request

The shared records of the integrated design, for every site type: the site, the goal, the baseline, the least-cost upgrade that reaches the goal, the grid compliance of that same design, and the verdict. A result that contradicts itself cannot be built, and so cannot be read from a file either. This is PR 1a: `services/integrated_design/contracts.py`, its tests and a release note. Nothing in the app uses it yet.

- **Outcome, curves and goal states are worked out again from the rows.** A stored one that differs is refused. "Proven" needs every offered set that may cost less to be simulated and to fail.
- **A figure never looks better than it is.** A drawn range goes beyond its value on the bad side and holds what was not judged, with the reason. What a figure does not count holds it back. A unit without outage data does not count as one that never fails, and one without a price is not free.
- **A battery helps only by a stated control** (BATTERY-RELIEF-1, -2). Each battery of a design has its own treatment, with the reason when it does not count for sure. Where that matters, the baseline and the answer show the other figure beside, and it never decides.
- **"Validated" as the owner decided (VALIDATED-1).** An effect of known size is a line of its own in the figure and raises the bad end of its range. What no run counts, such as voltage dips, is a fixed table and stands beside the word. Anything this run left out refuses the word, and so does a part of the year scaled up, unless nothing changes over the year.
- **A lifetime cost has a range** when it counts the cost of outages, and says so when it does not. A set whose range overlaps the answer's leaves the outcome undecided, unless that set clearly misses the goal.
- **Figures of one row fit each other,** an exact figure cannot change on fresh draws, and a confirmation has at least the draws and the confidence of the search.
- **One site map in every row.** The sizes of the baseline and of each unit are part of each design's id.
- **Reading fails only with `ContractError`**, tested with junk in every field.

Spec: `.scratch/integrated-design/p0-verdict-engine-2.md`, points 1 to 11 and 18, point 19 (how a battery was treated), and the asks of GK A2 (13) and second pass (17) on eff145b4. `.scratch/integrated-design/p0-records.md` maps each point to its code and test, and holds the plan for PR 1b.

**Size.** About 5,300 lines, more than half of them tests. The records were split from the store (PR 1b) because of PR-About 5,300 lines, more than half of them tests.-1. About 2,850 lines were accepted before the 19 points were built; the rest came with them.

**Checks**
- Test time went from 99 s to about 30 s. The junk test reads the record the junk is in first, and the whole result only when that record lets it through.
- The search outcome agrees with an independent answer on 300 random searches with missing prices and sets left out.
- Mutants, first round: 953. Some are caught while the test file loads, because its example result is then refused, and not by a named test. Besides those of `mutants.py` they include the removal of each check. Six survive, all without effect on a result: three only widen the walk over the sets, one repeats a comparison that then finds the same sets, one is decided by rounding, and one moves the safety cap of 100,000 sets by one.
- Mutants, second round (every line changed since eff145b4, and the removal of each check there): 338, then 36 on the last change. 321 of the 338 were caught, some while the test file loads. Of the 17 others, 11 are caught now by added tests, three were in a rule that was then replaced, and three have no effect on a result; nor have the two left of the 36. Four of these five only repeat a comparison that a check for rounding makes again, and one turns the same yes or no around for every row.
- `prepush.sh`: all steps pass except vitest, which cannot run here without `node_modules`. No frontend file changed.
- `mp-code-review` ran on both axes. These findings stay:
  - The reader is written by hand, because it also enforces the number bounds and one error type.
  - `Target.rule` is stored although the index decides it, because package G already uses it.
  - "capex" stays, because `capex_eur` is the name used in the other services.

**Open**
- The words of the fixed table (`NOT_MODELLED`) are drafts: UX and GK GridSpine have them. A change of words changes no field.
- What the records still accept is listed in the module docstring.
- A candidate's `stage` is not checked against the site's periods.

**Shipped templates (ALL-TEMPLATES-1)**

| Template | Records | Running a design |
|---|---|---|
| Data centre, staged data centre | example stored and read back | missing until PR 2 |
| Microgrid, staged microgrid | example stored and read back | missing until PR 2 |
| Hydrogen hub, staged hydrogen hub | example stored and read back | missing until PR 2 |
| Staged ammonia plant | example stored and read back | missing until PR 2 |
| Staged concentrator | example stored and read back | missing until PR 2 |
| Hybrid power plant | example stored and read back | missing until PR 2 |

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked. (This description and the change are AI-generated.)

Session: session_01G7qCumW9RHVoAnnoajLBb6

https://claude.ai/code/session_01G7qCumW9RHVoAnnoajLBb6

---
_Generated by [Claude Code](https://claude.ai/code)_
