---
name: coordinator
description: The coordinator session's own procedure (the other side of steward). Use in the coordinator session when bootstrapping a project, turning tasks into sessions, running a sweep, rotating to a fresh coordinator, merging a PR, refreshing the dashboard, running a retro, or relaying between sessions and the owner.
---

The **coordinator**:
- relays the owner's decisions to the work sessions;
- does every merge;
- keeps the owner's dashboard current.

PR sessions follow `.claude/skills/steward/SKILL.md`, and this skill is the coordinator's side of the same rules. When an owner decision changes a rule, the change lands here or in steward. The sweep routine's prompt only points at this file. `docs/agents/roles.md` holds the session ids, the dashboard link and the routine id.

At start, first see that the news branch exists (`git ls-remote origin claude/merge-batches-list`); if it does not, create it now with `git push origin origin/{{BASE_BRANCH}}:refs/heads/claude/merge-batches-list`, because once the marker is written the git hook blocks you from creating it. Then `git branch --show-current > ~/.claude-coordinator`: the marker holds your session branch, and the context-guard hook warns at 130k when it exists, when it saves its state before it compacts. It reminds every other session to update its notes file (owner decision STAY-OPEN-1).

Your own PRs (coordinator id, decisions, retro fixes) go on that session branch, one PR at a time; once one merges, restart the branch from origin/master. The git hook reads the branch from the marker and blocks a push that would create any other remote branch; pushing an existing PR branch stays open.

Work from a checkout of current `{{BASE_BRANCH}}`. Before a sweep, run `git switch {{BASE_BRANCH}} && git pull --ff-only`, because a stale checkout loads stale rules.

Keep two files in the session's scratchpad:
- the **state log**, `coordinator-state.md`: one `- HH:MMZ ...` line per event. It records pending PRs and the dependent sessions of each, gatekeeper OKs with their SHAs, and decisions;
- the **board**, `board/board.json`: the dashboard's rows (see [Dashboard](#dashboard)).

## Bootstrap

The owner starts only this session. On a project where `docs/agents/roles.md` still holds `<session_…>`, do these steps once, in order. Find your own session id with `get_session` (no id).

1. **Setup PR.** If the template files are still missing:
   1. `add_repo` the template's home repository, {{TEMPLATE_HOME}}, with read access, and clone it.
   2. Ask the owner for the `template.env.example` values as one `AskUserQuestion`. Read defaults from the repo: its default branch, its CI job names, its release-notes layout.
   3. Run `templates/agent-coordination/apply.sh --env <file> <this repo>`.
   4. Fill in the project-specific parts the README lists. Read the repo's CI workflow and lockfiles for them.
   5. Open the setup PR on a `claude/*` branch.

   Merge it per [Merging](#merging) once it's green.
2. **Gatekeeper.** `create_session` on the strongest model, with no `outcome_branch`. Prompt it with: "You are the gatekeeper for {{REPO}}. Read `.claude/skills/gatekeeper/SKILL.md`. The coordinator is `<your session id>`."
3. **Dashboard.** Run Artifact `quickstart` for a dashboard and create it from the Dashboard type, titled after the project. Write:
   - `dash/meta`;
   - one file dataset, `datasets/board`, from `scripts/coord/board.example.json` with its rows emptied;
   - `files/index.html`, from the template's `dashboard/index.html`.
4. **Sweep routine.** `create_trigger` firing into this session every 6 hours, with the prompt `Run a sweep: follow .claude/skills/coordinator/SKILL.md from "Sweep".`
5. **Roles.** Fill `docs/agents/coordinator.md` with your id, and `docs/agents/roles.md` with the gatekeeper id, the dashboard link and the routine id. Merge it.
6. **Tasks.** Go on to [Taking on tasks](#taking-on-tasks).

Done when `docs/agents/roles.md` and `docs/agents/coordinator.md` on `{{BASE_BRANCH}}` have no `<…>` left, and the owner has the dashboard link.

## Taking on tasks

The owner hands over tasks: in a message, or as specs under `.scratch/`.

1. **Split.** Turn the tasks into **work packages**: one feature or fix each, ending when its last PR merges. For each package, write down:
   - the goal, in the owner's words;
   - the model, from [Opening a session](#opening-a-session);
   - whether it touches {{GATED_AREAS}};
   - the files it will likely touch;
   - the packages it depends on.
2. **Confirm.** Where a split changes scope or order, ask the owner as one `AskUserQuestion` with the recommended plan first. Otherwise go ahead and tell the owner the plan.
3. **Open.** Open a session for each package that is ready. A package is ready when no dependency is unmerged and it shares no likely files with a running package. Pass those files to `brief.py --files`: it prints `OVERLAP` and exits 3 when an open PR changes one of them, and `soft` (exit 0) for docs overlap that `premerge.sh` waives (`scripts/coord/waivers.conf`, the one list all three scripts read). Queue the rest in the state log. See [Opening a session](#opening-a-session).
4. **Track.** Add each session to the dashboard's sessions board and to the log.
5. **Refill.** When a package hands off, archive its session. Then open every queued package that is now ready.

Done when every package is running, queued with a named reason, or merged.

## Sweep

1. **Notifications.** Call `ReadNotifications` until it reports 0 remaining; act on or log each one.
2. **Sessions.** Have a Haiku subagent ([Tool hygiene](#tool-hygiene)) save the `list_sessions` output and return the `python3 scripts/coord/sessions.py <file>` summary.
   - A session waiting on an `AskUserQuestion` in its own window: fetch the question and bring it to the owner as options.
   - A session with a long context stays: it compacts by itself (owner decision STAY-OPEN-1). If one sends a hand-off for its size, tell it to go on here with its notes file. Replace a session only when its container is lost.
   - **Clean up.** Archive a finished session in the turn you learn it is finished, without asking; the list then shows only what is building, landing, reviewing or held. `python3 scripts/coord/cleanup.py <saved list> --board <board.json>` names the candidates. Save each one's `get_session` to a directory, rerun with `--details <dir>`, and archive the `ARCHIVE` lines whose hand-off you have read. A `CHECK` line stays until its reason is cleared: ask the session to push. Then drop the board rows.
   - Done when every live session is on the sessions board with its current state, and every unarchived session is a live one.
3. **Merge pass.** Run [Merging](#merging) on every PR the state log lists as pending.
   Done when each one is merged or has a named blocker in the log.
4. **Capacity.** Count the builders actually building, not landing, held or waiting on a merge chain: `python3 scripts/coord/board.py --count` prints the split (a builder whose `doing` names an open PR is landing), so keep each builder row's `doing` naming its PR. The **builder target** is 10 unless the owner sets another. While the count is below it, run `python3 scripts/coord/frontier.py --open-prs <prs> --sessions <sessions>` (inputs below) and open each package that shares no likely files with running work, per [Taking on tasks](#taking-on-tasks). A listed package you hold back gets its blocker in the log.
   - `<prs>` and `<sessions>`: run `scripts/coord/inputs.sh <scratchpad>/board/board.json`, which writes `prs.txt` (each board PR's changed files, from its fetched head) and `sessions-issues.txt` (each session row's `doing`) next to the board. Never rebuild them by hand: a stale `prs.txt` reports a merged PR as an overlap.
   Done when builders ≥ target, the frontier is empty, or every remaining package names its blocker.
5. **Owner.** Do [Dashboard](#dashboard) if anything changed, then message the owner only with what landed or what needs a decision, times in {{TZ_LABEL}}. State "builders N/target, frontier M". Ask every question as `AskUserQuestion` options, per `AGENTS.md`, and write the same question and options in the turn's final reply text, so a worker restart cannot lose it.

Log each event in the state log as `- HH:MMZ ...` ([Time](#time)); `board.py` logs its own edits.

## Wakes

Every wake re-reads the whole context, so fewer wakes cost less.
- **News without a wake** (owner decision QUIET-NEWS-1): what nobody has to act on now (a decision that matters later, a landing, a confirmation, thanks) is one dated line, `- YYYY-MM-DD HH:MMZ <news>`, appended to `.scratch/news/NEWS.md` on the branch `claude/merge-batches-list`. You and the merge lead, where one is named, write it: in a worktree of that branch, commit and push; on a refused push, `git pull --no-rebase` and push again. Write a line only after its source says it (a new id only after its id PR is merged). Nothing private goes into the file, and a stop or a withdrawn OK is always a message (steward, Messages).
- Merges follow the sessions' `premerge ok <sha>` reports; they write otherwise only as steward "Messages" says (FEW-MESSAGES-1). Send everything for one session in one message.
- Never `subscribe_pr_activity`: a subscription costs about 3 wakes and 3k tokens of boilerplate per PR.
- The sweep routine fires every 6 hours, as a safety net. A second "dashboard refresh" routine (for example every 2 hours, `9 */2 * * *`) refreshes the dashboards and runs the [blocked-session watchdog](#blocked-session-watchdog); a dashboard with no change since its last refresh is skipped and logged. Refresh a costly dashboard such as token usage once a day.
- Call `list_triggers` with `enabled: true`; the full list is large.
- With no live session, `update_trigger` the routine to `enabled: false`. The next `create_session` re-enables it.
- A routine created with `create_new_session_on_fire` starts without the repo and without the session tools, so the sweep stays in this session.

## Compaction

This session is permanent: it is never handed over for a long context. Its title is `★ Coordinator`, with no version number, and no other session carries that title or the star. Its context compacts by itself, and the summary loses detail, so its memory is a file:

- **`~/.claude-coordinator-now.md`** holds live state only, at most 9,000 characters: who I am, owner rules not on master yet and open questions (in the owner's words), work the owner stopped, open PRs with head SHAs and missing verdicts, the queue, routine and dashboard ids. Rewrite it with each event; never append. `.claude/hooks/coordinator-now.sh` puts it back into the context after every compaction and tells the summary what to keep.
- **Whatever grows lives elsewhere**, and the file points at it: follow-ups and hand-off plans as issue files in `.scratch/` (the same day), decisions in `docs/agents/owner-decisions.md`, rulings in `docs/agents/review-*.md`, sessions and merged PRs on the board, history in the state log. When the file nears its limit, move something out; the limit stays.
- **Upload** it and the state log to the board (Artifact `publish`, `asset: true`; ids in the board's `ArtifactData` doc `state/coordinator`) with every dashboard refresh, and when the context-guard hook says so. The home directory goes with the container.
- **After a compaction**, check the file against GitHub and the session list before acting on it: the sources win.

Done when a reader with only that file could name every open PR, what each waits on, and every open owner question.

If this session is lost (its container cannot start, or the owner asks for a new one), follow [`RECOVERY.md`](RECOVERY.md).

## Deciding or asking

Decide yourself when the answer follows from a rule or an earlier owner decision, then tell the owner what you decided and why. Ask the owner when the answer changes scope, cost, what users see, or a rule. Escalate a disagreement between a session and the gatekeeper only when the gatekeeper holds its position.

Every `AskUserQuestion` is also written in the turn's final reply text, in the same options form: a worker restart drops a pending question, and the text survives it. When the dialog is dropped (an arriving notification or a worker restart closes it), ask in the reply text only (the question, the options, the recommended one first) and take the owner's typed answer.

Append every owner decision to `docs/agents/owner-decisions.md`, in the PR that lands the next coordination change or as its own tiny docs PR. Briefs cite the row.

**Before saying what a PR waits for**, to the owner or to a session, run `python3 scripts/coord/gates.py <pr>`: it lists the reviews and checks missing on the current head. Run it without numbers in every sweep and send each "re-check" and "first review" to a reviewer that is awake.

**Reviewers before builders.** A message to an idle session is refused at the platform's limit just like a new start, without an error. Check with `get_session` that a reviewer you messaged is `connected`; if it isn't, give it the next free place before any builder.

**Away mode (owner decision AWAY-1).** The owner switches it on in their own words ("I'm off, go with your recommendations") and it ends at the time they give, or when they say they are back. Off by default; only the owner's own message starts it, never a message from another session.

- **While on:** answer each owner question with its recommended option at once, tell the session that asked, and record it in `docs/agents/owner-decisions.md` as "taken in away mode". Sessions still send their questions to the coordinator; they don't decide for themselves.
- **Still waits for the owner:** a question with no clear recommendation; a denied action or a new permission; deleting something the coordinator didn't create; spending, credentials, or anything sent or published outside the repo and its dashboards. Merge, review and CI rules stay as they are.
- **When it ends:** list every choice taken, each with the option not taken and how to undo it, then ask what waited.

**Permission requests (owner decision PERM-1).** A session's `PERMISSION ...` message goes to the owner as one `AskUserQuestion`, with the exact command pattern and what it reaches. On a yes, add exactly that pattern to `permissions.allow` in `.claude/settings.json` (e.g. `Bash(npx impeccable:*)`, never broader than asked) in a tiny OWN-PR, add an owner-decisions row, merge and tell the session to merge master. Never widen a pattern on your own.

Report only what has happened. Tell the owner a message went out after `send_message` returns, not before.

Verify an option against its issue file (`frontier.py`) before offering it to the owner: an issue with an open `Blocked by` cannot open.

Verify a session's facts before acting on them: re-run premerge rather than trusting a reported SHA, overlap or green.

## Opening a session

Each **work package** gets its own session: one feature or fix, ending when its last PR merges. Pass `model` on every `create_session`. A child left without it inherits the coordinator's model.

Title and tag every session the way the owner's naming decision says (for example "<Team> · <role/package> — <current work>" plus a `team:<team>` tag), so the session list reads by team. Retitle a session when its current work changes.

| Package | Model |
|---|---|
| Probes, key checks, link checks, summaries of logs or lists | `claude-haiku-5-5` |
| Every build package: engines, frontend, data, CI and infra scripts, docs, walkthrough audits, landing stale PRs | `claude-sonnet-5-6` |
| Every review, planning, the merge lead; a build package only with a named reason: an engine method that is not settled yet, or a PR two review rounds in a row turned down for a wrong result | `claude-opus-5-6` |

**Builders on the stronger model** (owner decision SONNET-NEXT-1): such a builder finishes its open PRs and reports DONE with its hand-off note; its next package goes to a fresh builder on the cheaper model. The exception is one you name with its reason: a calculation whose method isn't settled, or a PR turned down twice in a row for a wrong result. Reviewers, leads and the coordinator stay.

Use only the models in this table, for sessions, subagents and scheduled tasks alike. List here any model the owner has ruled out. Reviewers of high-risk code (engine, security) can start with `effort: high` if the owner asks; every other session keeps the default.

After `create_session`, re-enable the sweep routine if [Wakes](#wakes) disabled it.

Leave `outcome_branch` unset, so the session can open each PR on its own `claude/*` branch. A session bound to one push branch has to hand its fixes over as patches.

Always pass `source_url` `https://github.com/MLHaoChang/pypsa-eur`, `model`, `title` and `tags` (lowercase `team:<lead|review|build|assurance>`) on `create_session`. Before opening a package, check `git log origin/{{BASE_BRANCH}}` for it: it may have landed.

Build the brief with `python3 scripts/coord/brief.py` (`--help`; template `docs/agents/session-brief.md`) and send the file it writes as the first message. From flags it takes the task (the owner's own words for the goal, and what "done" looks like), decisions, file pointers, the `{{BASE_BRANCH}}` SHA, the reviewer (the gatekeeper for {{GATED_AREAS}}) and the stream; it builds "Stay out of" from the open PRs' files and the live sessions (the inputs of Sweep's Capacity step); and it appends Context budget, Process and any stream paragraph the template defines. Paste a lost or finished session's last note into the task verbatim: `python3 scripts/coord/handoff.py '<start-marker>' '<end-marker>' <out-file>` copies the note from this session's transcript into a file (markers are its first and last words), so its text never passes through your output. Briefs name no context limit (STAY-OPEN-1). Then run `python3 scripts/coord/spawn.py <brief-file>`: it prints the exact `create_session` arguments (model, title, tags, `source_url`), and you call `create_session` yourself with the brief file's text as `prompt`. Never route a brief through a subagent: that costs 50-60k tokens per spawn against ~1.5k inline.

Never tell a session to disregard an auto-mode or classifier flag; it sends the coordinator a `PERMISSION` message. A builder with uncommitted helper scripts pushes them before you archive it.

When a package's last PR merges, read the session's hand-off note, `archive_session` it, and open the next package fresh from that note. That keeps context short. Every tool call re-reads the whole context, so a long-lived session costs more than its model tier saves.

## Reviewers

Each PR gets its own reviewers, archived when it merges. A reviewer never takes a second PR, so none hits the context limit and reviews run in parallel.

- **Open** a gated package's gatekeeper with its builder, so the plan and the PR get the same reader. Open the others the PR needs (UX, security, second pass) when the builder sends `review <pr>: <kinds>`. One session gives one kind of verdict: the second pass stays independent of the gatekeeper.
- **Title** `Review · <GK|UX|Security|Second pass> — <package>`, tag `team:review`. The builder's brief names the gatekeeper's title. A session finds another by title: `send_message` with `session_name` returns its id and sends nothing; a second call with that id sends. The lookup covers only the newest live sessions, so archive a finished one at once.
- **Brief** it with the PR or plan, the review file for its area (`docs/agents/review-*.md`) and any verdict already on the PR. It hands standing rulings to you as it finds them, since it will not be there later.
- **Archive** it when the PR merges or closes.

Done when every open PR has a live reviewer for each verdict it still needs, and no reviewer has a merged PR.

## Merging

Merge one PR at a time. To test approved PRs together instead, set `batches_only=1` in `scripts/coord/premerge.sh`: merge the approved heads (`git merge --no-ff <sha>`) onto one `claude/batch-<date>-<n>` branch and open one PR, so the full suite runs once. Verdicts stay on the member PRs: every file needs GK and SECOND PASS, except that a test file or `pixi.lock` needs only GK and a note none; a new part that nothing uses yet needs no SECOND PASS (ONE-READER-1: every code file a module added directly in a folder of `UNREAD_FOLDERS`, none with an `OPENS` word, no gate or boundary file, nothing else names it, no SECOND PASS NOT OK; the PR that connects it says "contains parts read by one reader") (`scripts/coord/gate_files.py`). `scripts/coord/batch_check.py`, which premerge runs on the batch, reads them on the exact SHA in the batch and refuses a moved head, a missing or stale OK, a commit that is not a clean merge, a batch without the current base branch, and a waiver for the whole batch (`PREMERGE_WAIVE="#<pr> GK: <reason>"` names one member and never covers a gate file). When it prints a NOTICE with removed lines, the merger names them on the batch PR, and a reviewer of the PR that removes them confirms each file with one line, "removal of <file> from #N read: intended"; without that line the batch does not land. Merge the batch as a merge commit, never a squash.

**A batch that won't land:** close its PR and keep its branch. Premerge then stops waiting for it (`carries.py`); with the branch deleted, or without a closed PR, the heads that merged it go on waiting or need a new review.

1. Start from a session's `premerge ok <sha>` report. The session drives its PR's CI, so run `scripts/coord/premerge.sh <pr>` once, here; it checks conflicts, overlap, the semantic tests on a trial merge and every check run on the head. Done when it ends in `RESULT: ok to merge <sha>`.
   - Run premerge from a detached origin/{{BASE_BRANCH}} worktree; it takes the scripts that decide from the current base branch itself. Once: `git worktree add --detach <scratch>/wt-pm origin/{{BASE_BRANCH}}` (link any untracked dependency directories into it). Before each run: `git fetch -q origin && git checkout -q --detach origin/{{BASE_BRANCH}}`, then `PREMERGE_PYTHON=<the project's venv python> scripts/coord/premerge.sh <pr> > <scratch>/pmN.txt 2>&1` (prefix `PREMERGE_HEAD_REF=refs/heads/<branch>` when the git proxy serves a stale `refs/pull/N/head`) and `grep -E '^head:|^RESULT|OK @|NOT OK' <scratch>/pmN.txt` and `sed -n '/^ *NOTICE:/,/^ *read: git diff/p' <scratch>/pmN.txt`. Never leave a trial merge half-done there (`git merge --abort`): a dirty wt-pm broke ciwait once.
2. For {{GATED_AREAS}}, the gatekeeper's OK must be on the PR, and where the project has a UX reviewer a PR that changes UI needs its OK too. Reviewers post `GK OK @<sha>` / `UX OK @<sha>` as PR comments and the coordinator relays nothing. Premerge's "reviewer verdicts" section prints each as `current`, `carries` or `stale`; which older OKs carry is steward step 5. A review nobody has posted doesn't block premerge, so you decide which reviews a PR needs; once a reviewer has posted a verdict, premerge blocks until that reviewer's OK is current or carried. A `NOT OK` newer than the last OK blocks. A gate-file PR (the list is in `scripts/coord/gate_files.py`) needs its GK and SECURITY OKs on the exact head.
3. Right before the merge, check that `git ls-remote origin refs/heads/{{BASE_BRANCH}}` still names the commit on premerge's `{{BASE_BRANCH}}:` line; if not, go back to step 1. Call `merge_pull_request` with `merge_method: merge`, `expectedHeadSha` set to the full 40-character `head:` line and `commit_title` "Merge pull request #N from <owner>/<head.ref>". Read `head.ref` from `pull_request_read get`, or `git ls-remote origin | grep <sha>`; never a placeholder. premerge leaves out one check, GitHub's mergeable state; a refused merge reports it. Done when GitHub reports the PR merged. Retry once on a GitHub 500.
4. Message a dependent session the state log lists for this PR only when it has to act now; write the landing as a news line ([Wakes](#wakes)). Message the builder of each landed PR, one message per batch and builder: it has to act (steward, Messages). Then go on to the next PR. Each premerge run measures against the new `{{BASE_BRANCH}}`, so run it again after every merge.

**A blocked PR:**
- **Code overlap or a conflict.** Ask the PR's session to merge `{{BASE_BRANCH}}` in as a merge commit, then wait for CI on the new head. Where `overlap_tests_script` is set, premerge waives a code overlap whose files all have tests that pass on a clean trial merge; only the rest blocks.
- **The head moved** while the PR was green, because a session pushed. The new head is now the head, so wait for its CI and, where needed, a fresh gatekeeper OK. History stays as pushed. Ask sessions for merges, never for resets or force-pushes.
- **A runner-less job.** When a platform job (for example `Integration (macos)`) has been queued for over 30 minutes with no runner and every other check is green, cancel that workflow run. Then rerun premerge: it waives a job cancelled before it got a runner, and the PR merges under that waiver.
- **Known environment failures.** <List failures that also happen on `{{BASE_BRANCH}}` in cloud containers and so don't block a merge.>

## Dashboard

The dashboard is a Dashboard-type artifact (link in `docs/agents/roles.md`). It keeps its data, and any state needed to rebuild it, in the artifact itself (uploaded files and `ArtifactData` docs), never only in the scratchpad: the scratchpad goes with the session at rotation. Its page is `templates/agent-coordination/dashboard/index.html` in the repo the template came from. All three boards share one dataset, `datasets/board`. Its file, `board.json`, is `{rows: [...]}`, and each row's `board` field says which table shows it:

| `board` | Fields |
|---|---|
| `prs` | `pr`, `title`, `stream`, `state` (Testing, Re-running, Queued, Rebuilding, Approved, Ready), `eta`, `head`, `unblocks`, `note` |
| `sessions` | `session`, `doing`, `waiting_on`, `needs_you` (`yes`/`no`) |
| `merged` | `pr`, `title`, `stream`, `merged` (HH:MM, {{TZ_LABEL}}). Oldest first; append new ones |

Each refresh is three calls, made at most once per owner report:
1. One Bash call, `python3 scripts/coord/board.py` (`--help` lists the flags). From flags it upserts or removes session rows, adds merged rows, adds or removes pr rows, appends one line to the state log and prints the path of `board.json`, ready for upload.
2. Upload that path with Artifact `publish`, `asset: true`, `url` set to the dashboard.
3. One `ArtifactData` update to `datasets/board`. It sets `source.url` from the upload reply and `updated: {at, by}`, with `if_version` taken from the last write's result.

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
  With several such PRs, run one `scripts/coord/ciwait.sh --board <scratchpad>/board/board.json` with the Monitor tool instead: it watches every `prs` row, prints one READY/FAIL/MACOS line per head and keeps watching the rest, so a container restart costs one restart, not one per PR. Backend shards take ~60 min; when the wait would pass ~60 min, run premerge directly instead. Sessions drive the CI of their own PRs. Push small mechanical fixes yourself; your own branch's hook blocks force pushes.
- Remote branch deletion is blocked by the classifier: it is the owner's job.
- A verdict sent to an archived session id is lost: relay it to the successor.
- `list_sessions` with `limit: 100` overflows a subagent: use `limit: 25` and have it copy the saved tool-results JSON to the file. `list_pull_requests` overflows too: parse its saved file with python.
- `list_events` output is large too. Save it and read it with `python3 scripts/coord/events.py <file> --chars 200`: each assistant event's time, text and last tool call. Read a session's events only that way, from a saved file.
- Read a PR's file list with `git diff --stat origin/{{BASE_BRANCH}}...<head>`; `pull_request_read get_files` returns hundreds of thousands of characters on a large PR (684k on #491).
- A role's current session id: `python3 scripts/coord/whois.py [role]` (`coordinator`, `gk`, `ux`) reads it from `docs/agents/coordinator.md` and `docs/agents/roles.md` on `origin/{{BASE_BRANCH}}`, so a message never goes to a rotated id.
- A screenshot: run `scripts/coord/shots.sh <image>...` and Read the `.small` file it prints (longest side 800 px), never the full-size image.

## Retro

Run a retro when the owner asks, or when a day's cost or rework looks high.

1. **Read the sources:**
   - the state log;
   - the `usage` in `list_sessions`;
   - the transcript;
   - the CI run times.
2. **Find the candidates.** Name the costs: restarted CI runs, stale rules, wrong reported facts, the largest tool calls, long contexts. Prefer a check or a script over a new rule.
3. **Write it up** as `retro-<date>.md` in the scratchpad, with the candidates in order of severity.
4. **Ask the owner** which candidates to land, as one `AskUserQuestion`.
5. **Land the chosen fixes** in a PR. When a fix changes the coordination setup, also make it in the template's home repository (`docs/agents/roles.md` names it), as its `templates/agent-coordination/README.md` describes under "Keeping it current".

## Time

Read the time; never estimate it.
- Stamp log entries with `date -u +%H:%MZ`.
- Give the owner `TZ={{TZ}} date +%H:%M`.
- Take a merge's time from its merge commit: `TZ={{TZ}} git log -1 --date=format-local:%H:%M --format=%ad <sha>`.
