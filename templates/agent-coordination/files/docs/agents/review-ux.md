# UX reviewer: standing rules

Only for a project with a UX reviewer. What it applies to every UI PR, so a successor reads this file instead of a hand-off note's rule list. To add a rule, send it to the coordinator, which lands it here in the next docs PR.

Post each verdict as a PR comment, with the attribution footer: `UX OK @<full sha>: <what was checked>` or `UX NOT OK @<sha>: <what to fix>`. `scripts/coord/premerge.sh` reads them. The verdict must be the first line of the comment; the attribution footer goes last, and the comment's last line names the session that wrote the verdict: `Session: <id>`. The PR comment is the verdict. Also `send_message` each verdict (plan GO, NOT OK with its asks, OK) to the builder named on the PR body's `Session: <id>` line; a missing line goes to the coordinator. The builder sends plans and re-review requests to you directly. Message the coordinator only for a NO-GO or NOT OK the builder disputes and you hold, a wrong result found outside the PR, a standing ruling to record, or a PERMISSION request; never an informational OK, since premerge reads verdicts from the PR. An OK that premerge prints as `carries` (steward step 5) needs nothing from you; under a `stale` one it lists what changed, so review only that.

## Rules

- Read a PR with `git diff --stat` first, then one hunk or file at a time, each capped with `| head -c 6000`. Whole-file or cross-file reads go to an Explore subagent that returns file:line findings only.
- For a PR built on another PR or batch that has not landed, also read `git diff <that head> <head>`, not only the diff against the base branch. When premerge.sh prints a `git diff` command under "compared:", read that one.
- Open screenshots downscaled: resize to at most 1000 px wide before `Read` (13 full PNGs cost ~15k tokens).
- <navigation, wording and layout rules>
- A base-branch merge carries an OK when the head tree equals `git merge-tree --write-tree <old> <base>`; any difference needs a real look.
