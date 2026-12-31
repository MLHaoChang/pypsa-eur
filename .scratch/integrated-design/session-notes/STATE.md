> Superseded on 31 December 2026: every PR of this work is merged. See `.scratch/handover/work/pc4bR1LY.md` on `claude/merge-batches-list`.

# Where the integrated design pages stand (24 December 2026, 06:45 UTC)

Working notes of the page builder, not for merging. Delete this branch at the end.

| PR | Head | State |
|---|---|---|
| #3283 report | fc28a704da6ed0aea2ab217fa2122548278af835 | all OKs, batch 23 |
| #3300 stored goal | 89ef990b54b5d5f279770331b5d8ed0471d23d47 | both GK OK, asked for batch 27; UX asked for a formal verdict |
| #3144 site facts 1a | 4b80e7d7b05906df31f9d77dc9fe0048abb8a3f2 | all OKs, batch 27 |
| #3322 site facts 1b | fb3fa1ddb952ad0844f6e997d9461ae80708029e | GK A2, GK app, second pass, planning lead OK; P0's look at `contract_by_period` and SCHEMA_VERSION 5 is open |
| #3313 goal page | 99ab02338e898c3ab5c1f6bbe9e7d3aa9625f146 | GK app, second pass, Security OK; UX's renewal for one label is open |
| #3345 goal page reads the site facts | d6dc2c1ecce3e198388c8ae7c3ad96d20a001e56 | reviews asked: UX, GK app, GK A2, planning lead, second pass, Security |

The first five heads stay as they are unless a reviewer asks. GK app's condition: the batch's full run is green, with
`test_run_profile_microgrid.py` and `test_energy_hub_templates_e2e.py` in it.

## Next

1. Answer the reviews of #3345.
2. PR 6, Run: readiness, start, steps, cancel, quick estimate (`build-plan.md` on `claude/integrated-design-pages`).
   It needs P0's PR 2 and has a lane of its own, one design at a time (DESIGN-QUEUE-1).
3. The PR that lists the pages, with the release note. Before it: a design that cannot be read is named in the report;
   the chapter does not change through a comment; the whole answer stays under 1 MB; a warning about unsaved
   changes; "as first sized" instead of "as first dimensioned" on the result page and in the report (UX).
4. At the end: remove this branch and `claude/integrated-design-goal-wip`.

## How to work here

- Worktrees are gone with the container. `git worktree add <dir> <branch>`, then link `node_modules` in the frontend.
- `check.sh`: prepush, the copy guard and the named tests; pushes only when all pass. Its paths name the old scratch folder.
- `scripts/coord/affected-tests.py --base <head of the PR below>`: the PR's own affected tests, in full.
- `warm2.py <worktree> <module> <test file> [<commit>]`: planted errors, on the lines changed since the commit.
- Page examples: `python -m tests.test_integrated_design_goal_page`. Pictures: `scripts/integrated-goal-shots.mjs`.
