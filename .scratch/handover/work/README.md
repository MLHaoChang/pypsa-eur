# State notes, one per session

The owner wants everything readable from Git, so that another tool could take over later. **Nothing changes for you now: keep working, nobody is stopped.** At your next step's end, at the latest about 20 minutes after the coordinator's message:

1. **Push your unfinished work** to your own branch, finished or not (commit title "WIP: ..."). If your PR is in the open batch #3624 (#3598 #3306 #3607 #3556 #3603 #3609 #3611 #3612), or your push would cancel approvals you need today, push to a side branch `<branch>-wip` instead. No force push, no rewriting.
2. **Write `<last 8 characters of your session id>.md`** in this folder on branch `claude/merge-batches-list` (detached worktree, `git pull --ff-only`, push, retry). Under 80 lines:
   - Role, session id
   - Tasks and PRs, each with branch and full head sha
   - Done
   - Unpublished: what, where it is now (after step 1 ideally nothing)
   - Next step, and what you wait for
   - Findings and verdicts that aren't on GitHub yet, with sha (reviewers: all of them; also what you have read halfway)
   - Measurements and local test results, with the command
   - Files only you should change at the moment
3. The repository is public: no unfixed security faults, private figures, keys or personal data. Send those to the coordinator by message only.

No answer to the coordinator is needed, unless something can't be pushed. Keep the note current at each later step's end.
