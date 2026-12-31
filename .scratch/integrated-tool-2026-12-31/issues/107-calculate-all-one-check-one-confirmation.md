# Calculate all: one check, one confirmation, every scenario

Status: ready-for-agent
Blocked by: 105 PR 2, 106 PR 2, 101, 102
Size: 2 PRs, about 600 lines each
Can start before the new pages: yes, after its blockers; the button is task 110

Owner, 31 December 2026: quick scenarios, a tree, all calculated together, compared. Facts: `../scenarios-together.md` (master 20b89ef806). Builder track: **Scenarios together**. Led by: planning lead. Reviewed by: GK app, SP18, Security (a route starts many runs).

## What

- **One check over all:** task 101's list is run per scenario, and the findings are shown once with the scenarios they belong to ("fuel price above the usual range: in 4 of 12"). A check that doesn't read a changed value runs once for all. Missing or wrong input in one scenario stops that scenario only; the others can start, and the list says which won't.
- **One confirmation:** the owner's answer for task 102 holds: one button confirms all unusual values of all scenarios that were shown. The server gets the hashes, as in task 102.
- **Start:** one request queues every scenario that is out of date or has no result; one that is up to date isn't calculated again, and the answer says how many were skipped. The estimate ("12 scenarios, 3 at once, about 40 minutes") comes from `run_slots` and the last run times.
- **While it runs:** state, progress and stop per scenario, and "stop all". A failed one shows its cause and "calculate again" for itself. The group has one record: who started it, which scenarios, which ended how.
- **Afterwards:** a changed base value marks every scenario that reads it out of date (task 37); the group's record then reads "3 of 12 out of date".

## Done when

- Twelve scenarios, one with a missing input and one that fails in the solver: ten results, two causes, and the comparison (task 109) shows ten with two marked.
- Closing the browser or restarting the app doesn't lose the group: waiting scenarios start again, a run that was cut off reads "stopped by a restart" (the bundle's durable run, `study_chain/bundle_run.py`, is reused for this, not rebuilt).
- A member who may not change the project can't start it.

## Tests

The case above; a second "calculate all" while the first runs starts nothing twice; mutant: one failure stops the queue.
