# State note: session …QD9oz9dA (builder, tasks 89 then 84)

Updated: 2026-12-31 09:03 UTC

## Task 89, part 1: one place for what a new unit gets (no value moves)
- PR #3629, branch `claude/one-default-per-parameter`, head `dcd7acbb18b8330dfa0350c778fe5a5b7c653f6e`.
- Verdicts: GK A2 OK at that head. Waiting: GK app 2 (not started), second pass SP17, Security's word, CI backend shards.
- Next: when CI is green and all verdicts are in, `scripts/coord/premerge.sh 3629` and "ready for batch <sha>" to the merge lead.

## Task 89, part 2: a new battery holds 4 hours, efficiency from the library
- Branch `claude/new-battery-four-hours` (stacked on #3629), head `ef79e5671`, pushed. No PR yet.
- Built: battery values by carrier rule (`services/asset_schema/new_unit_defaults.py`), request schema fills them for
  the assistant, quick add and form; a file's empty cells (`services/new_unit_fill.py`, Excel and CSV import);
  stamps naming the library pack and row; initial charge in % of capacity for an existing fixed-size unit
  (`fields.charge_units`); list in `.scratch/defaults-disagree/list.md`; release note.
- Tests: `pypsa-gui/backend/tests/test_new_unit_defaults.py` (51 pass), frontend type-check clean.
- The old/new table went to the coordinator at 09:01 UTC; nothing is merged before the owner has seen it.
- Running: an independent review with hand mutations. Then: fix findings, `scripts/coord/prepush.sh`, open the PR,
  ask reviews (GK app 2 or GK app, GK A2, SP17, UX, Security).

## Task 84: a missed product costs its own price
- Not started. #3295 was closed unmerged; waits on #3231 (it changes `project_templates/eh_staged_hubs.py`).
- Plan: missed hydrogen costs the price of bought hydrogen with CO2 plus a fifth, marked assumed; plan goes to
  GK A2 and finance first; before/after table to the owner if a template's plan changes.

## To take over
- Read the orders `.scratch/integrated-tool-2026-12-31/issues/89-*.md` and `84-*.md` on this branch, then the list
  `.scratch/defaults-disagree/list.md` on `claude/new-battery-four-hours`.
