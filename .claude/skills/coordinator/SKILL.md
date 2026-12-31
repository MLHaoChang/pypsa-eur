---
name: coordinator
description: The coordinator session's own procedure (the other side of steward). Use in the coordinator session when turning tasks into sessions, running a sweep, rotating to a fresh coordinator, merging a PR, refreshing the dashboard, running a retro, or relaying between sessions and the owner.
---

The **coordinator** relays the owner's decisions to the work sessions, answers for every merge (the merge lead does them) and keeps the owner's dashboard current. PR sessions follow `.claude/skills/steward/SKILL.md`. This skill is the coordinator's side of the same rules. Owner decisions that change a rule land here or in steward; the sweep routine's prompt only points at this file.

At start, `git branch --show-current > ~/.claude-coordinator`: the marker holds your session branch, and the context-guard hook warns the coordinator at 130k when it exists; the coordinator then compacts instead of handing over ([Compaction](#compaction), owner decision COORD-PERM-1). It reminds every other session to update its notes file (owner decision STAY-OPEN-1).

Your own PRs (coordinator id, decisions, retro fixes) go on that session branch, one PR at a time; once one merges, restart the branch from origin/master. The git hook reads the branch from the marker and blocks a push that would create any other remote branch; pushing an existing PR branch stays open.

Work from a checkout of current master. Before a sweep, run `git switch master && git pull --ff-only`. A stale checkout loads stale `AGENTS.md`, steward and `scripts/coord/`.

## Sweep

1. **Notifications.** Call `ReadNotifications` until it reports 0 remaining; act on or log each one.
2. **Sessions.** Have a Haiku subagent ([Tool hygiene](#tool-hygiene)) save the `list_sessions` output and return the `python3 scripts/coord/sessions.py <file>` summary.
   - A session waiting on an `AskUserQuestion` in its own window: fetch the question and bring it to the owner as options.
   - A session with a long context stays: it compacts by itself (owner decision STAY-OPEN-1). If one sends a hand-off for its size, tell it to go on here with its notes file. Replace a session only when its container is lost.
   - **Clean up (owner decisions ARCHIVE-CLEAN-1, ARCHIVE-AUTO-1).** Archive a finished session in the turn you learn it is finished, without asking; the list then shows only what is building, landing, reviewing or held. `python3 scripts/coord/cleanup.py <saved list> --board <board.json>` names the candidates. Save each one's `get_session` to a directory, rerun with `--details <dir>`, and archive the `ARCHIVE` lines whose hand-off you have read. A `CHECK` line stays until its reason is cleared: ask the session to push. Then drop the board rows.
   - Done when every live session is on the sessions board with its current state, and every unarchived session is a live one.
3. **Merge pass.** Run [Merging](#merging) on every PR the state file lists as pending.
   Done when each one is merged or has a named blocker in the log.
   - **Stale declarations** (RETRO-COST-1). PRs that serve a declared route leave its route-parity declaration or `KNOWN_GAPS` row in place; the checks list them as stale and pass. When `python -m smoke.prune_stale_declarations` (from `pypsa-gui/backend`) prints anything, run it with `--apply` and land the result as a small coordinator PR. It also lowers `_KNOWN_GAPS_CEILING` to the rows left.
4. **Capacity.** Count the builders actually building, not landing, held or waiting on a merge chain: `python3 scripts/coord/board.py --count` prints the split (a builder whose `doing` names an open PR is landing), so keep each builder row's `doing` naming its PR. There is no cap on builders or reviewers (owner decisions BUILDERS-OPEN-1, REVIEWERS-OPEN-1): open every package that shares no likely files with running work, as fast as its reviews can keep up, on every hand-off and merge and not only in a sweep. Speed never lowers a review or a test. The platform limits how many sessions run at once, whatever their role: a refused start stays pending and keeps its prompt, so message that session when a place frees, reviewers first. To find the next packages, run `python3 scripts/coord/frontier.py --open-prs <prs> --sessions <sessions>` (inputs below) and open each package that shares no likely files with running work, per [Taking on tasks](#taking-on-tasks). A listed package you hold back gets its blocker in the log.
   - `<prs>` and `<sessions>`: run `scripts/coord/inputs.sh <scratchpad>/board/board.json`, which writes `prs.txt` (each board PR's changed files, from its fetched head) and `sessions-issues.txt` (each session row's `doing`) next to the board. Never rebuild them by hand: a stale `prs.txt` reports a merged PR as an overlap.
   Done when every ready package has a builder, the frontier is empty, or every remaining package names its blocker.
5. **Owner.** Do [Dashboard](#dashboard) if anything changed, then message the owner only with what landed or what needs a decision, times in CEST. State how many builders are building, and how many packages are ready. Ask every question as `AskUserQuestion` options, per `AGENTS.md`, and write the same question and options in the turn's final reply text, so a worker restart cannot lose it.

Log each event in the state file as `- HH:MMZ ...` ([Time](#time)); `board.py` logs its own edits.

## Wakes

Every wake re-reads the whole context, so fewer wakes cost less.
- **News without a wake** (owner decision QUIET-NEWS-1): what nobody has to act on now (a decision that matters later, a landing, a confirmation, thanks) is one dated line, `- YYYY-MM-DD HH:MMZ <news>`, appended to `.scratch/news/NEWS.md` on the branch `claude/merge-batches-list`. You and the merge lead write it: in a worktree of that branch, commit and push; on a refused push, `git pull --no-rebase` and push again. Write a line only after its source says it (a new id only after its id PR is merged). Nothing private goes into the file, and a stop or a withdrawn OK is always a message (steward, Messages).
- Heads and approvals go to the merge lead; sessions write here only as steward "Messages" says (FEW-MESSAGES-1). Send everything for one session in one message.
- Never `subscribe_pr_activity`: a subscription costs about 3 wakes and 3k tokens of boilerplate per PR.
- The sweep routine fires every 6 hours, as a safety net. A second routine, cron `9 */2 * * *` UTC, refreshes the dashboards every 2 hours (owner decision DASH-2H-1) and runs the [blocked-session watchdog](#blocked-session-watchdog); a dashboard with no change since its last refresh is skipped and logged. Token usage refreshes once per Berlin day (TOKENS-DAILY-1).
- Call `list_triggers` with `enabled: true`; the full list is large.
- With no live session, `update_trigger` the routine to `enabled: false`. The next `create_session` re-enables it.
- A routine created with `create_new_session_on_fire` starts without the repo and without the session tools, so the sweep stays in this session.

## Compaction

This session is permanent (owner decision COORD-PERM-1): it is never handed over for a long context. Its title is `★ Coordinator`, with no version number, and no other session carries that title or the star (owner decision COORD-TOP-1). Its context compacts by itself, and the summary loses detail, so its memory is a file:

- **`~/.claude-coordinator-now.md`** holds live state only, at most 9,000 characters: who I am, owner rules not on master yet and open questions (in the owner's words), work the owner stopped, open PRs with head SHAs and missing verdicts, the queue, routine and dashboard ids. Rewrite it with each event; never append. `.claude/hooks/coordinator-now.sh` puts it back into the context after every compaction and tells the summary what to keep.
- **Whatever grows lives elsewhere**, and the file points at it: follow-ups and hand-off plans as issue files in `.scratch/` (the same day), decisions in `docs/agents/owner-decisions.md`, rulings in `docs/agents/review-*.md`, sessions and merged PRs on the board, history in the state file. When the file nears its limit, move something out; the limit stays.
- **Upload** it and the state file to the board (Artifact `publish`, `asset: true`; ids in the board's `ArtifactData` doc `state/coordinator`) with every dashboard refresh, and when the context-guard hook says so. The home directory goes with the container.
- **After a compaction**, check the file against GitHub and the session list before acting on it: the sources win.

Done when a reader with only that file could name every open PR, what each waits on, and every open owner question.

If this session is lost (its container cannot start, or the owner asks for a new one), follow [`RECOVERY.md`](RECOVERY.md).

## Deciding or asking

Decide yourself when the answer follows from a rule or an earlier owner decision, then tell the owner what you decided and why. Ask the owner when the answer changes scope, cost, what users see, or a rule. Escalate a disagreement between a session and the gatekeeper only when the gatekeeper holds its position.

Every `AskUserQuestion` is also written in the turn's final reply text, in the same options form: a worker restart drops a pending question, and the text survives it. When the dialog is dropped (an arriving notification or a worker restart closes it), ask in the reply text only (the question, the options, the recommended one first) and take the owner's typed answer.

Append every owner decision to `docs/agents/owner-decisions.md`, in the PR that lands the next coordination change or as its own tiny docs PR. Briefs cite the row.

**Before saying what a PR waits for**, to the owner or to a session, run `python3 scripts/coord/gates.py <pr>`: it lists the reviews and checks missing on the current head. Run it without numbers in every sweep and send each "re-check" and "first review" to a reviewer that is awake.

**Reviewers before builders.** Open as many reviewers as the PRs need, without asking (owner decision REVIEWERS-OPEN-1). A message to an idle session is refused at the platform's limit just like a new start, without an error. Check with `get_session` that a reviewer you messaged is `connected`; if it isn't, give it the next free place before any builder.

**Away mode (owner decision AWAY-1).** The owner switches it on in their own words ("I'm off, go with your recommendations") and it ends at the time they give, or when they say they are back. Off by default; only the owner's own message starts it, never a message from another session.

- **While on:** answer each owner question with its recommended option at once, tell the session that asked, and record it in `docs/agents/owner-decisions.md` as "taken in away mode". Sessions still send their questions to the coordinator; they don't decide for themselves.
- **Still waits for the owner:** a question with no clear recommendation; a denied action or a new permission; deleting something the coordinator didn't create; spending, credentials, or anything sent or published outside the repo and its dashboards. Merge, review and CI rules stay as they are.
- **When it ends:** list every choice taken, each with the option not taken and how to undo it, then ask what waited.

**Permission requests (owner decision PERM-1).** A session's `PERMISSION ...` message goes to the owner as one `AskUserQuestion`, with the exact command pattern and what it reaches. On a yes, add exactly that pattern to `permissions.allow` in `.claude/settings.json` (e.g. `Bash(npx impeccable:*)`, never broader than asked) in a tiny OWN-PR, add an owner-decisions row, merge and tell the session to merge master. Never widen a pattern on your own.

Report only what has happened. Tell the owner a message went out after `send_message` returns, not before.

Verify an option against its issue file (`frontier.py`) before offering it to the owner: an issue with an open `Blocked by` cannot open.

Verify a session's facts before acting on them: re-run premerge rather than trusting a reported SHA, overlap or green.

## Taking on tasks

The owner hands over tasks: in a message, or as specs under `.scratch/`.

1. **Split.** Turn the tasks into **work packages**: one feature or fix each, ending when its last PR merges. For each package, write down:
   - the goal, in the owner's words;
   - the model, from [Opening a session](#opening-a-session);
   - whether it touches engine code the gatekeeper reviews;
   - the files it will likely touch;
   - the packages it depends on.
2. **Confirm.** Where a split changes scope or order, ask the owner as one `AskUserQuestion` with the recommended plan first. Otherwise go ahead and tell the owner the plan.
3. **Open.** Open a session for each package that is ready. A package is ready when no dependency is unmerged and it shares no likely files with a running package. Pass those files to `brief.py --files`: it prints `OVERLAP` and exits 3 when an open PR changes one of them, and `soft` (exit 0) for docs and catalogue overlap that `premerge.sh` waives (`scripts/coord/waivers.conf`, the one list all three scripts read). Queue the rest in the state file. See [Opening a session](#opening-a-session).
4. **Track.** Add each session to the dashboard's sessions board and to the log.
5. **Refill.** When a package hands off, archive its session. Then open every queued package that is now ready.

Done when every package is running, queued with a named reason, or merged.

## Opening a session

Each **work package** gets its own session: one feature or fix, ending when its last PR merges. Pass `model` on every `create_session`. A child left without it inherits the coordinator's model.

Title and tag every session per owner decision NAMING: pass `title` as "<Team> · <role/package> — <current work>" (teams Lead, Review, Assurance, Build) and set the matching `team:<team>` tag with `set_session_tags`. Retitle a session when its current work changes.

| Package | Model |
|---|---|
| Probes, key checks, link checks, summaries of logs or lists | `claude-haiku-5-5` |
| Every build package: engines, frontend, data, CI and infra scripts, docs, walkthrough audits, landing stale PRs | `claude-sonnet-5-6` |
| Every review, planning, the merge lead; a build package only with a named reason: an engine method that is not settled yet, or a PR two review rounds in a row turned down for a wrong result | `claude-opus-5-6` |

**Builders on the stronger model** (owner decision SONNET-NEXT-1): such a builder finishes its open PRs and reports DONE with its hand-off note; its next package goes to a fresh builder on the cheaper model. The exception is one you name with its reason: a calculation whose method isn't settled, or a PR turned down twice in a row for a wrong result. Reviewers, leads and the coordinator stay.

Use only the models in this table, for sessions, subagents and scheduled tasks alike. Fable is never used (owner decision FABLE-NEVER-1). Engine (GK A) and security reviewers start with `effort: high` (owner decision REVIEW-EFFORT-1); every other session keeps the default.

After `create_session`, re-enable the sweep routine if [Wakes](#wakes) disabled it.

Leave `outcome_branch` unset, so the session can open each PR on its own `claude/*` branch. A session bound to one push branch has to hand its fixes over as patches.

Always pass `source_url` `https://github.com/MLHaoChang/pypsa-eur`, `model`, `title` and `tags` (lowercase `team:<lead|review|build|assurance>`) on `create_session`. Before opening a package, check `git log origin/master` for it: it may have landed.

Build the brief with `python3 scripts/coord/brief.py` (`--help`; template `docs/agents/session-brief.md`) and send the file it writes as the first message. From flags it takes the task (the owner's own words for the goal, and what "done" looks like), decisions, file pointers, the master SHA, the reviewer and the stream; it builds "Stay out of" from the open PRs' files and the live sessions (the inputs of Sweep's Capacity step); and it appends Context budget, Process, and for stream DC the CONFIDENTIALITY text (SAGC-1). Paste a lost or finished session's last note into the task verbatim: `python3 scripts/coord/handoff.py '<start-marker>' '<end-marker>' <out-file>` copies the note from this session's transcript into a file (markers are its first and last words), so its text never passes through your output. Briefs name no context limit (STAY-OPEN-1). Then run `python3 scripts/coord/spawn.py <brief-file>`: it prints the exact `create_session` arguments (model, title, tags, `source_url`), and you call `create_session` yourself with the brief file's text as `prompt`. Never route a brief through a subagent: that costs 50-60k tokens per spawn against ~1.5k inline.

Never tell a session to disregard an auto-mode or classifier flag; it sends the coordinator a `PERMISSION` message. A builder with uncommitted helper scripts pushes them before you archive it.

When a package's last PR merges, read the session's hand-off note, `archive_session` it, and open the next package fresh from that note. Context stays short that way. Every tool call re-reads the whole context, and Sonnet prices cache reads the same as Opus, so a long-lived session costs more than its model tier saves.

## Reviewers

Each PR gets its own reviewers, archived when it merges (owner decision REVIEWER-PER-PR-1). A reviewer never takes a second PR, so none hits the context limit and reviews run in parallel.

- **Open** a gated package's gatekeeper with its builder, so the plan and the PR get the same reader. Open the others the PR needs (UX, security, second pass) when the builder sends `review <pr>: <kinds>`. One session gives one kind of verdict: the second pass stays independent of the gatekeeper.
- **Title** `Review · <GK|UX|Security|Second pass> — <package>`, tag `team:review`. The builder's brief names the gatekeeper's title. A session finds another by title: `send_message` with `session_name` returns its id and sends nothing; a second call with that id sends. The lookup covers only the newest live sessions, so archive a finished one at once.
- **Brief** it with the PR or plan, the review file for its area (`docs/agents/review-*.md`) and any verdict already on the PR. It hands standing rulings to you as it finds them, since it will not be there later.
- **Archive** it when the PR merges or closes.

Done when every open PR has a live reviewer for each verdict it still needs, and no reviewer has a merged PR.

## Merging

The **merge lead** (id in `docs/agents/coordinator.md`) merges, under the coordinator's authority (owner decisions ORG-MERGE-LEAD-1, MERGE-AUTH-1), so premerge and CI stay out of this session. It follows this section.

**A new part that nothing uses yet (ONE-READER-1).** It lands with the GK OK alone when all of these hold: every file that isn't a note or a test is a module added directly in one of the folders of `UNREAD_FOLDERS` (`gate_files.py`: `services/adequacy`, `services/study`, `gridspine/drivers`, the frontend's `components` and `pages`); none holds an `OPENS` word (a way in, a secret, a call out, a changed or deleted file, a type declared for the whole app); none is a gate file or one `boundary.py` names; nothing else in the merged tree names it; and no SECOND PASS NOT OK stands. `premerge.sh` then prints "SECOND PASS: not needed, new part that nothing uses (ONE-READER-1)" with the files. Where it can't tell, the second reader stays. The PR that connects the part says "contains parts read by one reader: <files>" in its text, and its second reader reads them too.

Approved PRs are tested together (owner decision BATCH-TEST-1). Reviews stay per PR. The merge lead merges the approved heads (`git merge --no-ff <sha>`) onto one `claude/batch-<date>-<n>` branch, about 8 PRs or 5,000 lines at most, PRs that build on each other up to about 8,500 added lines (BATCH-SIZE-2) and unrelated PRs up to 10,000 (BATCH-SIZE-3), and opens one PR, so the full suite runs once (owner decision CI-FULL-1: it runs after approval, not on every push). One PR alone is a batch of one: no other PR can merge. Green: merge it as a merge commit, and every member shows as merged. When a member's branch needs the batch (a conflict or overlap), name the batch branch to its builder once, just before it lands (MERGE-ONCE-1). Red: the PR at fault leaves, and the rest go on a new batch branch. A conflict that needs a hand leaves the member out.

Verdicts stay on the member PRs; the batch PR needs no OK of its own. Premerge on the batch PR runs `scripts/coord/batch_check.py`, which replaces the check by hand:
- Every commit since master is a clean merge (its tree equals `git merge-tree` of its parents) of master or of the current head of one open PR against master.
- A member that holds commits of another open PR needs that one in the batch too, or landed first. The script's docstring says which PR a shared commit belongs to and what it does not see. A line in the batch PR's text, `HOLDS #<member> #<other> @<40-character sha>: <reason>`, lets one part through: the sha is the one the block names, and the script itself checks that the other PR has every OK it needs on it and no NOT OK after it. An OK on a later commit does not count: merge that commit into the member first.
- Each member's verdicts are read from its own PR, on the exact SHA in the batch, or carried to it (steward step 5): GK and SECOND PASS for every file, except that a test file or `pixi.lock` needs no SECOND PASS (owner decision TEST-REVIEW-1) and a note none, and a new part that nothing uses yet needs no SECOND PASS either (owner decision ONE-READER-1); UX for screens; and GK and SECURITY on the exact head for a gate file (owner decision GATE-FILES-1). `scripts/coord/gate_files.py` says what is a note and what a gate file: `docs/agents/`, the skills and any script are no notes.
- The batch PR's own latest Test run ran every shard, the QA job and both browser journeys, and all passed. A member labelled `lands-in-batch` ran no tests of its own; this run is its test.
- The batch holds current master, or the next rule passes it. Otherwise merge master into the batch and let the full run finish again.
- **A batch that won't land:** close its PR and keep its branch. Premerge then stops waiting for it (`carries.py`); with the branch deleted, or without a closed PR, the heads that merged it go on waiting or need a new review.
- **Two batches side by side** (SAME-TREE-1): build batch B on batch A's exact head, so both are tested at once, at most two in flight. Land them in order. B then passes without master's merge of A only while the content is the same as tested: a merge base whose tree equals master's, and every first-parent commit of master that B does not hold merges into B as B's own tree. The script prints `does not hold master <sha>, but its content is the same and was tested`; a refusal names (a), (b) or (c) and the commit. A red, or a member leaves A: build B again on the new A and test it; never patch it. Before you land B, look at master's own run since A landed: a real failure stops the landing, and no script checks that.

When it prints a NOTICE with removed lines, the merge lead names them on the batch PR, and a reviewer of the PR that removes them confirms each file with one line, "removal of <file> from #N read: intended". Without that line the batch does not land.

If a head moved, a verdict changed or an OK is missing, it refuses the batch: build a new one without that member. A waiver names one member, `PREMERGE_WAIVE="#<pr> GK: <reason>"`; it is printed, goes in the batch PR's body too, and never covers a gate file. A waiver for the whole batch is refused. A member from a fork needs `PREMERGE_ALLOW_FORK=<pr>`.

Before you build the batch, `python3 scripts/coord/gates.py <member> …` shows what each member still needs. "SECURITY: first review (<file>, <why>)" means Security reviews it or posts "no review needed" (SECURITY-ASK-1); "not named by the rule" means you ask only if you know it crosses a trust boundary.

1. Start from the sessions' `ready for batch <sha>` reports. Run `scripts/coord/premerge.sh <batch-pr>` when the batch's full run is green, and again right before the merge; it covers the members, conflicts, overlap, the semantic tests on a trial merge, template sync and every check run on the head. Done when it ends in `RESULT: ok to merge <sha>`.
   - On "TEMPLATE NOT UPDATED", ask the session to port the change to `templates/agent-coordination/`.
   - When the change is specific to this project, rerun with `PREMERGE_TEMPLATE_SYNC=skip` instead and log why.
   - Run premerge from a detached origin/master worktree, never from the batch's or a member's branch. It takes the scripts that decide from current master itself, whatever the worktree holds, but `premerge.sh` has to be master's to do so. Once: `git worktree add --detach <scratch>/wt-pm origin/master`, then `ln -sfn /home/user/pypsa-eur/pypsa-gui/frontend/node_modules <scratch>/wt-pm/pypsa-gui/frontend/node_modules`. Before each run: `git fetch -q origin && git checkout -q --detach origin/master`, then `PREMERGE_PYTHON=/root/.venv-pypsa-gui/bin/python scripts/coord/premerge.sh <pr> > <scratch>/pmN.txt 2>&1` (prefix `PREMERGE_HEAD_REF=refs/heads/<branch>` when the git proxy serves a stale `refs/pull/N/head`) and `grep -E '^head:|^RESULT|OK @|NOT OK' <scratch>/pmN.txt` and `sed -n '/^ *NOTICE:/,/^ *read: git diff/p' <scratch>/pmN.txt`. Never leave a trial merge half-done there (`git merge --abort`): a dirty wt-pm broke ciwait once.
2. Check the reviews. A PR that changes more than tests and notes needs a current `GK OK` and `SECOND PASS OK`, a PR that changes UI `UX OK` too, and one that touches a trust boundary `SECURITY OK` (owner decision VERDICT-PR); each is the first line of a PR comment, `<who> OK @<sha>`. `batch_check.py` blocks when a member lacks a GK, SECOND PASS, UX or SECURITY OK its files need (SECURITY: `scripts/coord/boundary.py`, SECURITY-ASK-1), and once any of the four has posted a verdict, until that reviewer's OK is newer than their last NOT OK and current or carried. Ask Security by hand only where the rule names nothing and you know data crosses a boundary. `python3 scripts/coord/gates.py <pr>` lists what each PR still needs. Which older OKs carry is steward step 5.
3. Right before the merge, check that `git ls-remote origin refs/heads/master` still names the commit on premerge's `master:` line; if not, go back to step 1. Call `merge_pull_request` with `merge_method` merge (never squash: a member shows as merged only when its commits reach master), `expectedHeadSha` set to the full 40-character `head:` line and `commit_title` "Merge pull request #N from MLHaoChang/<head.ref>". Read `head.ref` from `pull_request_read get`, or `git ls-remote origin | grep <sha>`; never a placeholder (#767 merged as ".../PLACEHOLDER"). GitHub's mergeable state is the one check premerge leaves out; a refused merge reports it. Done when GitHub reports the PR merged and the merge commit's tree equals the tested head's (`git rev-parse <merge>^{tree} <head>^{tree}`); if they differ, stop and report it. Retry once on a GitHub 500.
4. Message a dependent session the state file lists for this PR only when it has to act now; write the landing as a news line ([Wakes](#wakes)). Message the builder of each landed PR, one message per batch and builder: it has to act (steward, Messages). Then go on to the next PR. Each premerge run measures against the new master.

**A blocked PR:**
- **Code overlap or a conflict.** Ask the PR's session to merge master in, as a merge commit, then wait for CI on the new head. Premerge waives a code overlap whose files all have tests that pass on a clean trial merge; only the rest blocks.
- **The head moved** while the PR was green: a session pushed, even if the push was an unneeded master merge. The new head is the head, so wait for its CI. History stays as pushed: the coordinator asks sessions for merges and never asks for resets or force-pushes.
- **Two PRs both touch `harness/catalogue.py`.** Nothing to regenerate (RETRO-COST-1): the inventory, route-parity and control-matrix JSON are built in memory by their `--check`s and not committed, and new error kinds and route-parity declarations go in `.d/` fragment files. Only a real conflict in `catalogue.py` needs the PR's session.
- **A runner-less macOS job** (owner decision 2026-10-21). When `Integration (macos)` has been queued for over 30 minutes with no runner and every other check is green, cancel that workflow run (`actions_run_trigger`, `cancel_workflow_run`). Then rerun premerge: it waives the cancelled job, and the PR merges under that waiver.
- **A README or error-kinds overlap** (owner decisions 2026-10-21, RETRO-COST-1). Premerge itself treats `harness/README.md` as docs. New error kinds go in `pypsa-gui/tool-error-kinds.d/` fragments, which never overlap; an overlap in the base `tool-error-kinds.json` is an ordinary code overlap, waived when the manifest tests pass on a clean trial merge. Don't ask for a master merge for these.
- **A library-gap register overlap** (owner decision REGISTER-OVERLAP-1). Overlap only in `register/build_register.py`, `register/source-consumer-register.json` or `baseline/native-inventory.json` under `.scratch/library-gap-implementation/` is waived when, on a clean trial merge, `build_register.py --check` and the register tests pass. Register-touching LG PRs need not wait for each other; when the check fails, the later PR's session regenerates the register after a master merge.
- **An environment-only failure.** In cloud containers `test_harness_provider_parity` fails 4 tests, because `~/.venv-pypsa-gui` lacks `requests`. Master fails the same way, so it doesn't block a merge.

## Dashboard

The owner has three dashboards. Each keeps its data, and any state needed to rebuild it, in the artifact itself (its uploaded files and `ArtifactData` docs), never only in the scratchpad: the scratchpad goes with the session at rotation.

| Dashboard | Link | Datasets | Refresh |
|---|---|---|---|
| Coordinator board | https://claude.ai/artifact/GCvn8s9zSM6JfwsJ4bsATk | `datasets/board` | Every 2 h (DASH-2H-1 routine), plus with each owner report that changes a PR or a session |
| Feature progress | https://claude.ai/artifact/4LgN19kQBYxwMNnDnnoybL | `datasets/tasks` | Every 2 h (DASH-2H-1 routine), plus after a merge that finishes an issue |
| Token usage | https://claude.ai/artifact/Y4gNYH7a7Ns43GaGfNmg68 | `datasets/daily`, `datasets/sessions`, `state/usage` | Once a day, in the 20:09 UTC firing (TOKENS-DAILY-1; USAGE-REVIVE-1 set the method) |

Every refresh uploads a file (Artifact `publish`, `asset: true`, `url` set to that dashboard) and points the dataset at it: an `ArtifactData` update that sets `source.url` from the upload reply and `updated: {at, by}`, with `if_version` taken from the last write's result (after a rotation, a `get` returns it).

**Coordinator board.** All three boards share one dataset, `datasets/board`. Its file, `board.json`, is `{rows: [...]}`, and each row's `board` field (`prs`, `sessions` or `merged`) says which table shows it. The page splits the rows with one calc per board.

A row is `{board:'merged',pr,title,stream,merged:'HH:MM'}`, `{board:'prs',pr,title,stream,state,head}` or `{board:'sessions',session,doing,waiting_on,needs_you}`.

Each refresh is three calls, made at most once per owner report:
1. One Bash call, `python3 scripts/coord/board.py` (`--help` lists the flags). From flags it upserts or removes session rows, adds merged rows, adds or removes pr rows, appends one line to the state file and prints the path of `board.json`, ready for upload.
2. Upload that path with Artifact `publish`, `asset: true`, `url` set to the dashboard.
3. One `ArtifactData` update to `datasets/board`. It sets `source.url` from the upload reply and `updated: {at, by}`, with `if_version` taken from the last write's result.

**Feature progress.** One row per subcomponent: each `.scratch/<feature>/issues/*.md` on master, plus the polish backlog, with a `stage` (Done, In review, In progress, Ready, Blocked by NN, Needs triage, Needs owner, Won't do) and a `note`. The owner wants it high level: core feature, area, percentage built and the names of what is missing. A `.scratch` row's `stage` comes from `python3 scripts/coord/frontier.py --stages --open-prs <prs> --sessions <sessions>` (inputs: Sweep's Capacity step), never by hand; only `note` and the polish rows are edited by hand. To refresh, download the current file (Artifact `read`, `path` set to the asset id in `datasets/tasks`'s `source.url`), run `python3 scripts/coord/tasks.py <tasks.json> --stages <frontier output> [--merged PR=<issue path>] [--note <issue path>=TEXT]` (an open PR already beats a listed session, so stages come out right; `--merged` marks an issue whose PR merged but whose file lacks `Status: done`), upload it and update `datasets/tasks`.

**Token usage.** Tokens and API-equivalent cost per Berlin day, over every Claude Code session on the account (Cowork sessions are not listed).

`list_sessions` returns no usage totals, but `get_session <id>` does (`external_metadata.usage`: cache read/write, input and output tokens, `cost_usd`), so each session is read one at a time (owner decision USAGE-REVIVE-1, which replaced USAGE-FREEZE-1).
1. A Haiku subagent pages `list_sessions` (`mine: true`, `limit: 25`, following `after_id`) for ids and `updated_at` only, and writes the ids of the sessions updated since the last run (`state/usage`'s last run time) into 3 files. Don't keep the `list_sessions` pages in `<scratchpad>/usage/`: they carry no usage field, and `usage.py` would zero those sessions' snapshots.
2. Three Haiku subagents, one per file, call `get_session` per id and append one compact JSON line each to `<scratchpad>/usage/gs-N.jsonl`: `{id, title, created_at, updated_at, session_context.model, external_metadata.{last_served_model, usage}}`. Combine the lines into `<scratchpad>/usage/page-gs.json` as `{"data": [...]}`.
3. Unless this session already ran it, restore the history: `ArtifactData get` of `state/usage`, download its `snapshots` asset (Artifact `read`, `path` set to the id) to `<scratchpad>/usage/snapshots.json`, and write `{"first_run": "<its first_run>"}` to `<scratchpad>/usage/meta.json`. Without this, the run starts the history again and credits each session's whole total to its last active day.
4. `python3 -I scripts/coord/usage.py <scratchpad>/usage` writes `daily.json`, `sessions.json` and the new `snapshots.json`.
5. Upload the three files, then one `ArtifactData batch`: `datasets/daily`, `datasets/sessions`, and `state/usage` with the new `snapshots` url.

### Blocked-session watchdog

Part of every 2-hourly dashboard refresh (SUPERAGENT-1). A session waiting on an `AskUserQuestion` in its own window can stall for hours unseen.

1. A Haiku subagent saves `list_sessions` (`mine: true`, `limit: 25`) and returns the lines of `python3 scripts/coord/sessions.py <file> --blocked-over 30`: sessions `requires_action` or `blocked` for over 30 minutes.
2. For each one, save its `list_events`, read it with `python3 scripts/coord/events.py <file> --chars 200`, and bring its pending question to the owner as `AskUserQuestion` options. Then send the answer to that session and log it.
3. No lines: log nothing.

Routine prompt to apply with `update_trigger` (append to the dashboard routine's prompt): "After the dashboard refresh, run the blocked-session watchdog in `.claude/skills/coordinator/SKILL.md` (Dashboard, Blocked-session watchdog): have a Haiku subagent save `list_sessions` and run `scripts/coord/sessions.py <file> --blocked-over 30`; for each line, fetch the session's pending question with `list_events` and `events.py` and bring it to the owner as options. No lines: log nothing."

## Tool hygiene

- Read check runs through `premerge.sh`, which prints only the runs that block, never through one-off check-run reads per PR.
- Start a long command with the tool's own background option. A `&` inside a background command detaches it, and its completion notice never arrives.
- `send_message` runs inline: it returns one line, so a subagent costs far more than the calls (60k against ~2k for 14 sessions).
- Session admin always runs in a Haiku subagent (`archive_session`, `set_session_title`, `list_triggers`, `list_sessions`, `get_session` of another session: each returns 2–8k tokens of JSON) (Agent tool, `model: haiku`) that returns one line, so the dumps stay out of this context:
  - retire a session: one `archive_session` call, no `get_session` or retitle (the board row holds the title); then drop its row with `board.py --remove-session <id>`. Before the row goes, the issue's status says done or its PR is merged: the row is what shows `frontier.py` that the package is taken. A row left as "to archive" stays on the board, and `brief.py` leaves it out;
  - `list_sessions`: save it and return the `sessions.py` summary;
  - `get_session` of another session.
- A PR with no session (the coordinator's own, or one whose driver rotated or is Codex, when only CI and premerge are left): start `scripts/coord/ciwait.sh 118 <pr>` with the Bash tool's `run_in_background` and `timeout` 7200000, one PR per call. It prints READY, FAIL, MACOS or TIMEOUT on the first hit: rerun it after a push.
- A worker restart drops a pending `AskUserQuestion` and kills background polls: repeat every question in reply text, and re-start `ciwait` after a restart.
  With several such PRs, run one `scripts/coord/ciwait.sh --board <scratchpad>/board/board.json` with the Monitor tool instead: it watches every `prs` row, prints one READY/FAIL/MACOS line per head and keeps watching the rest, so a container restart costs one restart, not one per PR. Backend shards take ~60 min; when the wait would pass ~60 min, run premerge directly instead. Sessions drive the CI of their own PRs. Push small mechanical fixes yourself; your own branch's hook blocks force pushes.
- Remote branch deletion is blocked by the classifier: it is the owner's job.
- A verdict sent to an archived session id is lost: relay it to the successor.
- `list_sessions` with `limit: 100` overflows a subagent: use `limit: 25` and have it copy the saved tool-results JSON to the file. `list_pull_requests` overflows too: parse its saved file with python.
- `list_events` output is large too. Save it and read it with `python3 scripts/coord/events.py <file> --chars 200`: each assistant event's time, text and last tool call. Read a session's events only that way, from a saved file.
- Read a PR's file list with `git diff --stat origin/master...<head>`; `pull_request_read get_files` returns hundreds of thousands of characters on a large PR (684k on #491).
- A role's current session id: `python3 scripts/coord/whois.py [role]` (`coordinator`, `gka`, `gkb`, `ux`, and any later `gka2`-style line of that file) reads it from `docs/agents/coordinator.md` on `origin/master`, so a message never goes to a rotated id.
- A screenshot: run `scripts/coord/shots.sh <image>...` and Read the `.small` file it prints (longest side 800 px), never the full-size image.

## Retro

Run a retro when the owner asks, or when a day's cost or rework looks high.

1. **Read the sources:**
   - the state file;
   - the `usage` in `list_sessions`;
   - the transcript;
   - the CI run times.
2. **Find the candidates.** Name the costs: restarted CI runs, stale rules, wrong reported facts, the largest tool calls, long contexts. Prefer a check or a script over a new rule.
3. **Write it up** as `retro-<date>.md` in the scratchpad, with the candidates in order of severity.
4. **Ask the owner** which candidates to land, as one `AskUserQuestion`.
5. **Land the chosen fixes** in one PR. When a fix changes the coordination setup, the same PR also changes `templates/agent-coordination/` and adds a dated entry to its `LEARNINGS.md`. premerge.sh's "template sync" section checks this.

## Time

Read the time; never estimate it.
- Stamp log entries with `date -u +%H:%MZ`.
- Give the owner `TZ=Europe/Berlin date +%H:%M` (CEST).
- Take a merge's time from its merge commit: `git log -1 --format=%cI <sha>`.
