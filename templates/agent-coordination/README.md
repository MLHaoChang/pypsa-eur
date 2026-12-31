# Agent coordination template

The multi-session setup this repo runs on, packaged for a new project:
- one **owner** sets direction;
- one **coordinator** session sets the project up, turns the owner's tasks into work packages, opens a session per package, relays decisions and does every merge;
- one **gatekeeper** session reviews the risky code;
- each **work session** follows the steward rules from branch to green, then hands off.

A new project starts with the coordinator alone. It creates everything else.

## Start a new project

Follow `BOOTSTRAP.md`. The owner creates the cloud environment and starts one
coordinator session with the prompt there. The coordinator then:
1. applies this template with `apply.sh` and merges the setup PR;
2. creates the gatekeeper session, the dashboard and the 6-hourly sweep routine;
3. records them in `docs/agents/roles.md` and its own id in `docs/agents/coordinator.md`;
4. splits the owner's tasks into work packages and opens a session for each ready one, on the model its task table picks.

The coordinator skill holds the steps, under "Bootstrap" and "Taking on tasks".

## What you get

| Path in the new repo | What it does |
|---|---|
| `AGENTS.md`, `.claude/CLAUDE.md` | Rules every session loads: roles, asking the owner, credentials, release notes, PRs |
| `.claude/skills/coordinator/SKILL.md` | Bootstrap, task intake, sweep, merge, dashboard, retro |
| `.claude/skills/steward/SKILL.md` | How a work session drives its PR to green and reports it |
| `.claude/skills/gatekeeper/SKILL.md` | Plan checks, repeated-failure help and head-exact reviews |
| `.claude/settings.json`, `.claude/hooks/session-start.sh` | SessionStart hook skeleton for cloud sessions. `permissions.deny` and `skillOverrides` drop the tools and skills no procedure calls from every session's starting context (see LEARNINGS, 10 Nov 2026) |
| `.claude/hooks/context-guard.sh`, `test-context-guard.sh` | PostToolUse hook: tells the agent to bring its notes file up to date once context passes 130k, then every +20k; the session stays open and compacts |
| `.claude/hooks/coordinator-now.sh`, `test-coordinator-now.sh` | PreCompact and SessionStart hook for the permanent coordinator: puts `~/.claude-coordinator-now.md` back into the context after a compaction and tells the summary what to keep |
| `.claude/hooks/block-dangerous-git.sh`, `test-block-dangerous-git.sh` | PreToolUse hook on Bash: allows a normal `git push`, blocks force-push, a coordinator push that creates a remote branch other than its own (`~/.claude-coordinator`), `reset --hard`, `rebase`, `commit --amend`, `filter-branch`/`filter-repo`, `clean -f`, `branch -D`; with its matcher tests |
| `docs/agents/roles.md` | The one place for the gatekeeper's session id, the dashboard link, the routine id and the template home |
| `docs/agents/coordinator.md` | The coordinator's session id; it changes only when a lost coordinator is replaced |
| `docs/agents/owner-decisions.md` | The owner's decisions, one row each; the coordinator appends, briefs cite a row |
| `docs/agents/review-gk.md`, `review-ux.md` | Each reviewer's standing rules, so hand-off notes carry only live state |
| `docs/agents/session-brief.md` | The first message the coordinator sends each new session |
| `docs/agents/evidence.md` | What a pull request shows as proof, and the working rules for every builder |
| `docs/agents/issue-tracker.md`, `triage-labels.md`, `domain.md` | Local markdown issues under `.scratch/`, triage roles, glossary layout |
| `scripts/coord/premerge.sh` | The whole merge gate: conflicts, overlap, optional semantic tests, reviewer verdict comments, every check run, every workflow run on the head |
| `scripts/coord/batch_check.py`, `gate_files.py` | Used by `premerge.sh` with `batches_only=1`: a batch PR (branch `claude/batch-*`) holds only clean merges of reviewed PRs and passed the full test run, and gate files need a GK and a SECURITY OK. `boundary.py` asks for a SECURITY verdict where a change is at a trust boundary (set your paths and words there) |
| `scripts/coord/carries.py` | The one rule for which later commits keep a reviewer's OK; `premerge.sh` runs it and `gates.py` imports it |
| `scripts/coord/gates.py` | The reviews and checks each open PR still needs on its current head; an overview, not the gate |
| `scripts/coord/sessions.py` | One line per live session from a saved `list_sessions` result, with context used |
| `scripts/coord/mutants.py` | AST mutants on the lines a PR changed in one module, run against one targeted test; prints survivors. A project-specific pre-push script (lint, the fixed contract tests first, mapped tests under a wall-clock cap, a random-order rerun, a diff guard such as `scripts/coord/prepush.sh` here) is written per project, with an affected-tests runner like `scripts/coord/affected-tests.py` (parallel pytest processes in the background, one summary line per test file under `.scratch/<branch>/` for a successor to read) |
| `scripts/coord/ciwait.sh` | Waits for CI on a PR that has no session; prints READY, FAIL, MACOS or TIMEOUT. `--board <board.json>` watches every `prs` row in one process and prints one line per PR head |
| `scripts/coord/inputs.sh` | Writes `frontier.py`'s `prs.txt` and `sessions-issues.txt` from the board's rows and the PRs' fetched heads |
| `scripts/coord/tasks.py` | Applies `frontier.py --stages` output, merge marks and notes to the feature dashboard's `tasks.json` |
| `scripts/coord/events.py` | Time, assistant text and last tool call per event from a saved `list_events` result |
| `scripts/coord/frontier.py` | The frontier from the issue headers: ready, unblocked, unclaimed issues no open PR or live session covers; `--stages` gives the dashboard stage per issue |
| `scripts/coord/waivers.conf` | The one list of waived overlap regexes (`docs_only_re`, ...) that `premerge.sh`, `frontier.py` and `brief.py` all read; frontier and brief print waived overlap as `soft` |
| `scripts/coord/spawn.py` | Prints the exact `create_session` arguments for a brief `brief.py` wrote, so the coordinator calls `create_session` itself (~1.5k tokens, not 50-60k through a subagent) |
| `scripts/coord/brief.py` | Fills `docs/agents/session-brief.md` from flags, adds Context budget, Process, any stream paragraph and a "Stay out of" naming the files each open PR changes (first 6, then "+N") and the live sessions |
| `scripts/coord/board.py` | Edits the dashboard's `board.json` from flags, logs the change and prints the upload path; `--list` prints the open-PR and session rows for a brief |
| `scripts/coord/board.example.json` | The dashboard's row shape |
| `scripts/coord/whois.py` | The current coordinator, gatekeeper and UX reviewer session ids, read from `docs/agents/coordinator.md` and `roles.md` on the base branch |
| `scripts/coord/handoff.py` | Copies a hand-off note from the session's own transcript into a file, between two markers, so the session never re-types it; cross-session message framing is stripped, so two notes join cleanly |
| `scripts/coord/shots.sh` | Downscales screenshots to 800 px on the longest side and prints the small file's path, which is the one a session reads |
| `{{RELEASE_NOTES_DIR}}/README.md`, `.github/workflows/release-notes-guard.yaml` | One release-note fragment per PR, so notes never conflict, plus a guard against editing the collated file |
| `.github/pull_request_template.md` | PR body headings, including the fragment line |

`files/` keeps `.claude/` and `.github/` as `dot-claude/` and `dot-github/`, so the harness doesn't load the template's skills as this repo's own. `apply.sh` writes them back under their dot names.

These stay in this folder and are not copied:
- `BOOTSTRAP.md`: the owner's one prompt;
- `LEARNINGS.md`: why each rule exists, by retro;
- `dashboard/index.html`: the dashboard page;
- `template.env.example`: the placeholder values.

## apply.sh

`templates/agent-coordination/apply.sh --env <values-file> <target-repo-dir>`

- The values file is `template.env.example`, filled in.
- `apply.sh` never overwrites a file that already exists. It lists what it skipped, and every `{{...}}` placeholder it couldn't fill; it exits 1 when any are left.
- After it runs, set the project-specific parts:
  - `.claude/hooks/session-start.sh`: install the project's dependencies.
  - `scripts/coord/premerge.sh`: `docs_only_re`, `semantic_re` and `semantic_cmd`. Point `semantic_cmd` at the interpreter the hook builds. To waive code overlaps that tests cover, write a script that maps a file to its tests and set `overlap_tests_script` and `overlap_test_cmd` (the contract is in the script's comments; this repo's `scripts/coord/overlap_tests.py` is an example).
  - To merge only batches that ran the full suite, set `batches_only=1` in `scripts/coord/premerge.sh`, make your CI run everything on `claude/batch-*` branches of the repository itself, and set your own check names, workflow and test setup files in `ci_required.py`, `batch_check.py` (`WORKFLOW`, `JOURNEYS`) and `gate_files.py`, which also holds your test folders and what counts as a note.
  - `.claude/skills/coordinator/SKILL.md`: the model table and the known environment failures.
  - `AGENTS.md`: "Project notes".
  - `.gitignore`: if it ignores `.claude/hooks/*`, add exceptions for `block-dangerous-git.sh`, `context-guard.sh`, `coordinator-now.sh` and their `test-*.sh` files, or the guardrail files are never committed.

| Placeholder | Example | Used in |
|---|---|---|
| `{{REPO}}` | `MLHaoChang/pypsa-eur` | premerge.sh, session brief, bootstrap |
| `{{BASE_BRANCH}}` | `master` | steward, coordinator, premerge.sh, guard |
| `{{TZ}}` | `Europe/Berlin` | coordinator time commands |
| `{{TZ_LABEL}}` | `CET/CEST` | owner-facing times |
| `{{GATED_AREAS}}` | `engine, finance and security code` | steward, gatekeeper, coordinator |
| `{{SLOW_CI_JOB}}` | `GUI backend` | steward (the job a push restarts) |
| `{{RELEASE_NOTES_DIR}}` | `doc/release-notes.d` | AGENTS.md, steward, fragments, guard |
| `{{RELEASE_NOTES_FILE}}` | `doc/release_notes.md` | guard |
| `{{TEMPLATE_HOME}}` | `MLHaoChang/pypsa-eur` | roles, coordinator bootstrap and retro |

Session ids, the dashboard link and the routine id are not placeholders. They
live only in `docs/agents/roles.md` (and the coordinator's in
`docs/agents/coordinator.md`), and every other file points there.

## CI

From the retros (see `LEARNINGS.md`):
- **Shard the slowest test job** into a matrix. Add one aggregate job under the old check name that `needs:` the shards, so branch protection still matches it. Every push restarts CI, so a shorter job makes everything cheaper.
- **Always upload junit XML and the full test log** as artifacts. A session can then read a failure without a re-run.
- **Keep the release-notes guard.** It ended the top-of-file conflicts that restarted CI.

## Keeping it current

This repo runs the live instance of the setup. When a rule changes here, from a retro, an owner decision or a fix, the same PR changes the template, and `LEARNINGS.md` gets a dated entry.

`scripts/coord/premerge.sh` enforces this. A PR that changes one of these live coordination files must also touch `templates/agent-coordination/`:
- `.claude/skills/steward/`
- `.claude/skills/coordinator/`
- `.claude/skills/retro/`
- `scripts/coord/`
- `docs/agents/session-brief.md`

When a change is specific to this project, such as a pypsa-gui test path in `semantic_tests`, the coordinator runs `PREMERGE_TEMPLATE_SYNC=skip scripts/coord/premerge.sh <pr>` and logs why.

**Intentional differences** between the live files and the template:
- The live files name pypsa-gui paths, tests, models and session ids. The template uses placeholders and `docs/agents/roles.md`. So the live `whois.py` reads four roles from `coordinator.md`, and the template's reads the gatekeeper and UX reviewer from `roles.md`; the live `shots.sh` also tries the backend venv and pixi pythons.
- The live premerge.sh also has the semantic test list, the assistant-inventory check, the error-kind tests, the frontend tool-list tests and the library-gap register waiver (`register_overlap_re`, REGISTER-OVERLAP-1); the template has an empty `semantic_re`.
- Bootstrap exists only in the template, because this repo is already set up. The live gatekeeper runs from its first message rather than from a skill file.

Learnings from another project that used the template come back here by hand: that project's coordinator sends them to this repo's coordinator, or the owner opens a PR.
