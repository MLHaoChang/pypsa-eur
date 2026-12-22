---
name: coordinator
description: The coordinator session's own procedure (the other side of steward). Use in the coordinator session when bootstrapping a project, turning tasks into sessions, running a sweep, rotating to a fresh coordinator, merging a PR, refreshing the dashboard, running a retro, or relaying between sessions and the owner.
---

The **coordinator**:
- relays the owner's decisions to the work sessions;
- does every merge;
- keeps the owner's dashboard current.

PR sessions follow `.claude/skills/steward/SKILL.md`, and this skill is the coordinator's side of the same rules. When an owner decision changes a rule, the change lands here or in steward. The sweep routine's prompt only points at this file. `docs/agents/roles.md` holds the session ids, the dashboard link and the routine id.

At start, `git branch --show-current > ~/.claude-coordinator`: the marker holds your session branch, and the context-guard hook warns at 300k when it exists, the same limit as every other session (owner decision COORD-CTX-1).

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
   - Check [Rotation](#rotation)'s trigger.
   - A session flagged `ROTATE` (over 300k context): ask it for its hand-off note (steward's Rotation), `archive_session` it and open the rest fresh from the note.
   - **Clean up.** Archive every session that is no longer needed, in the same turn you learn it is finished: its hand-off is read, nothing is unpushed, its last PR is merged or closed (or handed to you), and no successor or reviewer waits on it. Retired reviewers and coordinators count once their successor confirms. Never archive a running session, a held one with queued work, or one with an unanswered question. Every session ends its final report with "DONE, safe to archive". The session list then shows only what is building, landing, reviewing or held, and an archived session's row leaves the board.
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
- Merges follow the sessions' `premerge ok <sha>` reports. Never `subscribe_pr_activity`: a subscription costs about 3 wakes and 3k tokens of boilerplate per PR.
- The sweep routine fires every 6 hours, as a safety net. A second "dashboard refresh" routine (for example every 2 hours, `9 */2 * * *`) refreshes the dashboards and runs the [blocked-session watchdog](#blocked-session-watchdog); a dashboard with no change since its last refresh is skipped and logged. Refresh a costly dashboard such as token usage once a day.
- Call `list_triggers` with `enabled: true`; the full list is large.
- With no live session, `update_trigger` the routine to `enabled: false`. The next `create_session` re-enables it.
- A routine created with `create_new_session_on_fire` starts without the repo and without the session tools, so the sweep stays in this session.

## Rotation

A long context is this session's largest cost. Rotate to a fresh coordinator when `get_session` (no id) shows `context_usage.used_tokens` above 300k (owner decision COORD-CTX-1), or once a day, whichever comes first. The scratchpad is per session, so the new coordinator gets the state as content, not as files.

1. **Brief.** Write a coordinator brief at the top of the state log (`## Coordinator brief`, with [Time](#time)'s stamp). It holds live state only; the standing rules are in this skill, which the new coordinator reads:
   - the master SHA, from `git rev-parse origin/master` as you write;
   - pending PRs, each with its head SHA and the gatekeeper's OK for that SHA;
   - live sessions, each with its id and package;
   - owner decisions not yet in `docs/agents/owner-decisions.md`, in the owner's words;
   - open owner questions;
   - each dashboard's link and its datasets' last `ArtifactData` `if_version`, and the routine's trigger id.
2. **Upload the state.** Refresh the board ([Dashboard](#dashboard)), so the published `board.json` holds every local edit. Upload `coordinator-state.md` too (Artifact `publish`, `asset: true`, `url` the board) and record its id in the board's `ArtifactData` doc `state/coordinator` (`{state_asset, at, by}`). The successor downloads both files rather than retyping the brief or replaying board edits.
3. **Create.** `create_session` the new coordinator on this session's model, with a prompt that carries the state asset id, the open owner questions and this text: "You are the coordinator for {{REPO}}. Read `.claude/skills/coordinator/SKILL.md`. First, download the state file (Artifact `read`, `url` the board, `path` the state asset id) to `coordinator-state.md` in your scratchpad and `board/board.json` from `datasets/board`'s `source.url`, put your own id (`get_session`) in `docs/agents/coordinator.md` through a PR of its own that changes that one file only (never bundled with status or issue edits), opened and merged in the same sweep: docs-only PRs skip the backend shards, so it lands in minutes while every other session still messages the dead id, and `send_message` me when both files are saved."
   The new coordinator writes its session branch to `~/.claude-coordinator` (see the top of this skill).
   The new coordinator also runs Artifact `open` on each dashboard in [Dashboard](#dashboard). The app lists only the artifacts a session has published or opened, so without it the owner's panel shows no dashboard after a rotation.
4. **Hand over the routines.** The new coordinator recreates and rebinds both routines (the sweep and the dashboard refresh) itself, with no owner step: `get_trigger` each old one, `create_trigger` a copy with the same name, cron and prompt (`initiation: human_request`), then `update_trigger` the old one to `enabled: false`. If a `create_trigger` is refused, tell the owner which routine still points at the old session.
5. **Tell the sessions.** `send_message` the new id to every live session, builders and reviewers included, not only those that send you work. A reviewer's rotation is the same one-file `docs/agents/coordinator.md` PR, merged in the same sweep, before its new id is sent. When a reviewer or builder rotates, send its new id to the sessions that send it work. Status sweeps go in a separate docs PR.
6. **Archive** this session once the new coordinator confirms the brief is saved and the id PR is merged, not before. Until then it stays live and relays anything that reaches it to the new coordinator.

When this coordinator's children would hit the session-chain depth limit, the owner starts the successor at depth 0.

Done when the routine fires into the new session, every live session has the new id, and `docs/agents/coordinator.md` on `{{BASE_BRANCH}}` holds it and the old coordinator is archived.

## Deciding or asking

Decide yourself when the answer follows from a rule or an earlier owner decision, then tell the owner what you decided and why. Ask the owner when the answer changes scope, cost, what users see, or a rule. Escalate a disagreement between a session and the gatekeeper only when the gatekeeper holds its position.

Every `AskUserQuestion` is also written in the turn's final reply text, in the same options form: a worker restart drops a pending question, and the text survives it. When the dialog is dropped (an arriving notification or a worker restart closes it), ask in the reply text only (the question, the options, the recommended one first) and take the owner's typed answer.

Append every owner decision to `docs/agents/owner-decisions.md`, in the PR that lands the next coordination change or as its own tiny docs PR. Briefs cite the row.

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
| Frontend-only fixes, data, CI and infra scripts, docs, walkthrough audits | `claude-sonnet-5-6` |
| {{GATED_AREAS}}; design-first features; gatekeeper review | `claude-opus-5-6` |

After `create_session`, re-enable the sweep routine if [Wakes](#wakes) disabled it.

Leave `outcome_branch` unset, so the session can open each PR on its own `claude/*` branch. A session bound to one push branch has to hand its fixes over as patches.

Always pass `source_url` `https://github.com/MLHaoChang/pypsa-eur`, `model`, `title` and `tags` (lowercase `team:<lead|review|build|assurance>`) on `create_session`. Before opening a package, check `git log origin/{{BASE_BRANCH}}` for it: it may have landed.

Build the brief with `python3 scripts/coord/brief.py` (`--help`; template `docs/agents/session-brief.md`) and send the file it writes as the first message. From flags it takes the task (the owner's own words for the goal, and what "done" looks like), decisions, file pointers, the `{{BASE_BRANCH}}` SHA, the reviewer (the gatekeeper for {{GATED_AREAS}}) and the stream; it builds "Stay out of" from the open PRs' files and the live sessions (the inputs of Sweep's Capacity step); and it appends Context budget, Process and any stream paragraph the template defines. Paste a rotating session's hand-off note into the task verbatim: `python3 scripts/coord/handoff.py '<start-marker>' '<end-marker>' <out-file>` copies the note from this session's transcript into a file (markers are its first and last words), so its text never passes through your output. Briefs keep "Hand off at 300k" (USE-2) for builders and reviewers alike; never lower it per brief. Then run `python3 scripts/coord/spawn.py <brief-file>`: it prints the exact `create_session` arguments (model, title, tags, `source_url`), and you call `create_session` yourself with the brief file's text as `prompt`. Never route a brief through a subagent: that costs 50-60k tokens per spawn against ~1.5k inline.

Never tell a session to disregard an auto-mode or classifier flag; it sends the coordinator a `PERMISSION` message. A builder with uncommitted helper scripts pushes them before you archive it.

When a package's last PR merges, read the session's hand-off note, `archive_session` it, and open the next package fresh from that note. That keeps context short. Every tool call re-reads the whole context, so a long-lived session costs more than its model tier saves.

## Merging

Merge one PR at a time:

1. Start from a session's `premerge ok <sha>` report. The session drives its PR's CI, so run `scripts/coord/premerge.sh <pr>` once, here; it checks conflicts, overlap, the semantic tests on a trial merge and every check run on the head. Done when it ends in `RESULT: ok to merge <sha>`.
   - Run premerge from a detached origin/{{BASE_BRANCH}} worktree. Once: `git worktree add --detach <scratch>/wt-pm origin/{{BASE_BRANCH}}` (link any untracked dependency directories into it). Before each run: `git fetch -q origin && git checkout -q --detach origin/{{BASE_BRANCH}}`, then `PREMERGE_PYTHON=<the project's venv python> scripts/coord/premerge.sh <pr> > <scratch>/pmN.txt 2>&1` (prefix `PREMERGE_HEAD_REF=refs/heads/<branch>` when the git proxy serves a stale `refs/pull/N/head`) and `grep -E '^head:|^RESULT|OK @|NOT OK' <scratch>/pmN.txt`. Never leave a trial merge half-done there (`git merge --abort`): a dirty wt-pm broke ciwait once.
2. For {{GATED_AREAS}}, the gatekeeper's OK must be on the PR, and where the project has a UX reviewer a PR that changes UI needs its OK too. Reviewers post `GK OK @<sha>` / `UX OK @<sha>` as PR comments and the coordinator relays nothing. Premerge's "reviewer verdicts" section prints each as `current`, `carries (clean {{BASE_BRANCH}} merge)`, `carries (no <who>-gated file changed)` (a non-merge commit that changes no file in that reviewer's required set, set by `PREMERGE_GK_RE` / `PREMERGE_UX_RE`) or `stale`. Missing and stale OKs don't block premerge, so you decide: a gated PR needs a current or carried OK from each reviewer it needs. A `NOT OK` newer than the last OK blocks. Reviewers message the builder directly and send you no informational OKs (owner decision SUPERAGENT-1): you hear `premerge ok <sha>`, `ci-only` and hand-off notes, owner questions, a disagreement a reviewer holds, reviewer hand-offs at 300k and PERMISSION requests. Any push after a GK or UX OK needs a re-OK, unless it is a clean base merge whose tree equals `git merge-tree --write-tree <old-head> origin/{{BASE_BRANCH}}`. A hand-resolved conflict always needs a re-OK.
3. Call `merge_pull_request` with `merge_method: merge`, `expectedHeadSha` set to the full 40-character `head:` line and `commit_title` "Merge pull request #N from <owner>/<head.ref>". Read `head.ref` from `pull_request_read get`, or `git ls-remote origin | grep <sha>`; never a placeholder. premerge leaves out one check, GitHub's mergeable state; a refused merge reports it. Done when GitHub reports the PR merged. Retry once on a GitHub 500.
4. Tell each dependent session the state log lists for this PR, then go on to the next PR. Each premerge run measures against the new `{{BASE_BRANCH}}`, so run it again after every merge.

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
  - retire a session: one `archive_session` call, no `get_session` or retitle (the board row holds the title); then drop its row with `board.py --remove-session <id>`. A row left as "to archive" stays on the board, out of `inputs.sh`, until it is archived;
  - `list_sessions`: save it and return the `sessions.py` summary;
  - `get_session` of another session.
- A PR with no session (the coordinator's own, or one whose driver rotated or is Codex, when only CI and premerge are left): start `scripts/coord/ciwait.sh 118 <pr>` with the Bash tool's `run_in_background` and `timeout` 7200000, one PR per call. It prints READY, FAIL, MACOS or TIMEOUT on the first hit: rerun it after a push.
  With several such PRs, run one `scripts/coord/ciwait.sh --board <scratchpad>/board/board.json` with the Monitor tool instead: it watches every `prs` row, prints one READY/FAIL/MACOS line per head and keeps watching the rest, so a container restart costs one restart, not one per PR. Backend shards take ~60 min; when the wait would pass ~60 min, run premerge directly instead. Sessions drive the CI of their own PRs. Push small mechanical fixes yourself; your own branch's hook blocks force pushes.
- A `ci-only <pr> <sha>` hand-off from a session: archive the session, run `ciwait.sh` on the PR, push small mechanical fixes yourself, and open a fresh session from its hand-off note for anything bigger.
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
