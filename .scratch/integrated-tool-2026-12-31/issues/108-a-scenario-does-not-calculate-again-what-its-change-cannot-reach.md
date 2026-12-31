# A scenario doesn't calculate again what its change can't reach

Status: ready-for-agent
Blocked by: 28 (study chain for every template), 37, 107
Size: 2 PRs, about 600 lines each
Can start before the new pages: yes, after its blockers; no page

Owner, 31 December 2026: quick scenarios, a tree, all calculated together, compared. Facts: `../scenarios-together.md` (master 20b89ef806). Builder track: **Scenarios together**. Led by: planning lead. Reviewed by: GK A2, SP18, GridSpine.

## What

Every stage of the chain already has a fingerprint of the inputs it reads (`integrated_design/store.py:118`, `services/run_separability.py`). A scenario whose fingerprint for a stage equals its parent's takes the parent's record for that stage and shows "same as base". Nothing is estimated: equal fingerprint means equal inputs.

- **PR 1:** the lookup, in the one place where a stage starts; the taken record names where it came from. When the parent's record goes out of date, so does the taken one.
- **PR 2:** the proof that each fingerprint is complete. For every input of the calculation and every stage: change the input, and either the fingerprint changes or the stage's result provably doesn't. An input that a fingerprint misses is a fault in the fingerprint and is closed here. Without this proof PR 1 isn't switched on.

**Not done here, on purpose:** starting a solve from another scenario's solution. It can change which of several equally cheap plans comes out, so figures can move (`../scenarios-together.md`, section 3). If task 104 shows that it would save much, it becomes an option that the owner decides on with a before-and-after table.

## Done when

- A scenario that changes only a price reuses the grid checks; one that changes a cable reuses nothing downstream of it; both shown in the group's record.
- For all templates: every scenario's figures with and without reuse are equal to the last stored digit.

## Tests

The proof of PR 2 as a test over all inputs (as rule 10's test does); mutant: leave one input out of a fingerprint.
