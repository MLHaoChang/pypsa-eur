# State notes

One note per branch with unfinished work, **on that branch**: `.scratch/handover/work/<branch-slug>.md` (the branch name without `claude/` or `codex/`). It is written at the end of each step:

- **Goal:** task or PR, in one line
- **Done:** what works, with the commit
- **Next step:** the very next action
- **Half done:** files that are not finished
- **Open questions**
- **How to test:** exact commands
- **Measured:** results of long runs

Read all of them: `for b in $(git for-each-ref --format='%(refname)' refs/remotes/origin/claude refs/remotes/origin/codex); do git ls-tree -r --name-only $b .scratch/handover/work/; done | sort -u` after `git fetch origin`.
