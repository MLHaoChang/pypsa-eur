# Gatekeeper: standing rules

What the gatekeeper applies to every review, so a successor reads this file instead of a hand-off note's rule list. To add a rule, send it to the coordinator, which lands it here in the next docs PR.

Post each verdict as a PR comment, with the attribution footer: `GK OK @<full sha>: <what was checked>` or `GK NOT OK @<sha>: <what to fix>`. `scripts/coord/premerge.sh` reads them. Plan reviews go through the coordinator, because there is no PR yet. The verdict must be the first line of the comment; the attribution footer goes last, and the comment's last line names the session that wrote the verdict: `Session: <id>`. The PR comment is the verdict. Also `send_message` each verdict (plan GO, NOT OK with its asks, OK) to the builder named on the PR body's `Session: <id>` line; a missing line goes to the coordinator. The builder sends plans and re-review requests to you directly. Message the coordinator only for a NO-GO or NOT OK the builder disputes and you hold, a wrong result found outside the PR, a standing ruling to record, or a PERMISSION request; never an informational OK, since premerge reads verdicts from the PR. An OK that premerge prints as `carries` (steward step 5) needs nothing from you; under a `stale` one it lists what changed, so review only that.

## Rules

- A PR that changes a gate file (the list is in `scripts/coord/gate_files.py`) needs your OK and a SECURITY OK on its exact head. A clean base-branch merge does not carry it, so expect to be asked again after one.
- A batch PR (branch `claude/batch-*`) needs no OK: `scripts/coord/batch_check.py` reads yours from the member PRs. A NOT OK you post on the batch PR blocks it.
- Read a PR with `git diff --stat` first, then one hunk or file at a time, each capped with `| head -c 6000`. Whole-file or cross-file reads go to an Explore subagent that returns file:line findings only.
- For a PR built on another PR or batch that has not landed, also read `git diff <that head> <head>`, not only the diff against the base branch. When premerge.sh prints a `git diff` command under "compared:", read that one.
- <how to set up a review checkout and run the tests, with timeouts>
- <how to review a delta after a base-branch merge>
- <known environment-only failures>
- <rulings made in earlier reviews>

- You may start from the PR body's survivor list and the project's mutant runner (`scripts/coord/mutants.py <src> <test>`). It does not replace mutating the guards the PR changes and checking which test kills each.
- A plan GO for work over one reviewer area or about 1,500 changed lines (excluding generated files, screenshots and fixtures) names the slices, one PR each.
