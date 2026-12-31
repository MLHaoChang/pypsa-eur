# Session brief

The coordinator sends this as a new session's first message. `scripts/coord/brief.py` fills the first block from flags, appends the stream block when `--stream` names one, and writes the brief to a file for `create_session`; edit this file and the script reads the change. Fields the script leaves unset read "none". `@COORDINATOR@` becomes the `--coordinator` id (default: the caller's own).

```markdown
You are a session for {{REPO}}, commissioned by the owner through the coordinator session `@COORDINATOR@`.

**Task.** <What to build or fix, and the outcome that marks it done. One reviewer area, about 1,500 changed lines at most (PR-SIZE-1).>

**Owner decisions.** <keys only, e.g. `USE-1`, `OWN-PR`. Look each up with `grep -F '| KEY |' docs/agents/owner-decisions.md`; never read the whole file.>

**Read first.**
- <file or doc>: <why>

**Stay out of.** <Files or areas another session owns right now, and which session. brief.py builds it from the open PRs' changed files and the live sessions.>

**Dependencies.** <PRs that must merge first, or PRs this one must not conflict with; "none".>

**Review.** <Who reviews it: the gatekeeper for engine code, else "none required".> Does a user's number set the length of a loop or an array, or does data from a file, user or model now reach somewhere new? Then ask Security, also when the merge check does not (steward; SECURITY-ASK-1).

**Context budget.** You stay in this session: your context compacts by itself, so keep a notes file (steward skill, Compaction; owner decision STAY-OPEN-1). Keep tool output short: `| tail -8`, `grep -n` then `sed -n` of at most 60 lines, never whole files or whole diffs; background runs under 580 s. Before reading a big file, have an Explore subagent return a file:line map, then read only those line ranges, several per call; aim for under 120 turns to your first PR. Never load a full-size screenshot: run `scripts/coord/shots.sh` on the image and Read the `.small` file it prints. Builders and reviewers alike run reviews, mutant runs and long log reads in a subagent that returns a short summary. Never use a model the owner has ruled out for a subagent or a session.

**Leave it so that another could go on (owner decision HANDOVER-1).** At the end of each step, and before you stop: push your work, finished or not. If a push would cancel approvals, or the PR is in an open batch, push to a side branch with "-wip" at the end of its name instead. Then renew your state note on the branch `claude/merge-batches-list`, folder `.scratch/handover/work/`, file name = the last 8 characters of your session id plus `.md`: goal, done, next step, half-done files, open questions, how to test, results of long measurements. The repository is public: no keys, private figures or open security faults; those go to the coordinator. Work on a fault that is not public yet is not pushed until the coordinator says so.

**Evidence.** The PR body shows what `docs/agents/evidence.md` asks for; its working rules (reuse first, small tests first, never the same failed try twice) hold for you too.

**Process.** Before you start, and each time you next have work, read the news lines newer than your last look (steward, Messages). Follow `.claude/skills/steward/SKILL.md`: one PR on its own `claude/*` branch, a release-note fragment if the repo's guard requires one for the path, drive its CI, report `premerge ok <full head SHA>` (`ready for batch <full head SHA>` with `batches_only=1` in `premerge.sh`) and the `scripts/coord/premerge.sh` output to the coordinator `@COORDINATOR@` once green, and send questions to the coordinator as 2–4 options. The steward skill says what goes to whom (Messages) and which OKs carry (step 5; owner decision APPROVAL-CARRY-1).
```

## Stream CONFIDENTIAL

Example stream block: appended for `--stream confidential`. Rename the heading and replace the text with the project's own rule, or delete the section.

```markdown
**CONFIDENTIALITY (owner decision <KEY>).** <What the work derives from, and what may never appear in code, tests, PR text, commits or messages.>
```
