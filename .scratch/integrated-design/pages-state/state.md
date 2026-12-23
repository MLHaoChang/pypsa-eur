# State of the integrated-design pages, 23 December 2026, 20:45 UTC

Work in progress. This branch is only a copy to resume from: never merge it, no pull request.

- **Goal, stored (PR 5a):** the commit before this one, ccf3f27748bf851a8ca4710690a0d6a2a3b9603d, belongs on `claude/integrated-design-goal`. Its full check run was stopped before it ended, so it is **not** checked. Resume: put that commit on the branch, run `check.sh <worktree> claude/integrated-design-goal push <tests>`, fill HEADSHA and CHECKS in `pr-goal.md`, open the PR, ask GK A2 and GK app.
- **Report (#3283)** @fc28a704da6ed0aea2ab217fa2122548278af835: OK from UX and GK app. Open: second pass, Security, CI. Then `scripts/coord/premerge.sh 3283` and tell the merge lead.
- **#3228, #3245, #3250, #3262:** in batch 12 (#3274). Guards is red there for a screenshot of batch 10, fixed in batches 11 and 12; said on each PR.
- **Next:** 5b, the goal page (needs `site_facts` of G1 part 1b), then 6, the run.
- **Before the page is listed:** a design that cannot be read is named in the report; no model may change the chapter through a comment; the approval card shows a change late in a list of targets.
- The scripts have paths of a scratchpad that may be gone. In a worktree, set `PYTHONPATH=<worktree>:<worktree>/pypsa-gui/backend`.
