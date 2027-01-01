# Learnings behind the template

Why each rule exists, and where it lives now. Add a dated entry whenever a
retro or an owner decision changes the setup (see "Keeping it current" in
`README.md`). Newest last.

## 13 Oct 2026: coordination retro

- **One ~2 h test job multiplied every restart.** About 15 restarted runs in a day.
  - Fix: shard the slowest job into a matrix, and keep one aggregate job under the old check name so branch protection still matches it.
  - Lives in: README, "CI".
- **Release-note conflicts restarted CI six times.**
  - Fix: one fragment file per PR, enforced by a guard workflow.
  - Lives in: the fragment README, `.github/workflows/release-notes-guard.yaml`.
- **Rules lived in messages.** Sessions created before a rule changed kept the old one.
  - Fix: the rules live in the steward skill, which the cloud harness makes every PR session read from the head branch.
  - Lives in: steward.
- **Sessions reported wrong SHAs, overlap without a fetch, and green on cancelled runs.**
  - Fix: one committed gate script, whose output goes in every green report.
  - Lives in: `scripts/coord/premerge.sh`, steward "Report green".
- **Two semantic conflicts had no file overlap.**
  - Fix: run the semantic tests on a trial merge for risky paths.
  - Lives in: premerge.sh `semantic_re` / `semantic_cmd`.
- **Failures hid behind thousands of log lines.**
  - Fix: always upload junit XML and the full log as CI artifacts.
  - Lives in: README, "CI".
- **Older sessions asked questions in their own windows.** And a session bound to one push branch couldn't open its own PRs.
  - Fix: the session brief, and leave `outcome_branch` unset.
  - Lives in: `docs/agents/session-brief.md`, coordinator "Opening a session".
- **Owner-facing details.** Times go in the owner's zone, and every question is clickable options.
  - Lives in: AGENTS.md, steward "Questions".

## 14 Oct 2026: setup retro

- **The coordinator ran on a checkout 435 commits behind,** so it loaded stale rules.
  - Fix: sweep from a fresh pull of the base branch.
  - Lives in: coordinator intro.
- **The coordinator asked a session for a force-push** to undo an unneeded merge.
  - Fix: the moved head is the head; never reset.
  - Lives in: coordinator "A blocked PR".
- **The routine prompt duplicated the rules and went stale.**
  - Fix: the prompt only points at the coordinator skill.
  - Lives in: coordinator "Sweep timing", README.
- **The gate script and hand-run checks drifted.**
  - Fix: one test list, inside the script; the script is the whole gate.
  - Lives in: premerge.sh.
- **Check-run reads were the largest avoidable cost.**
  - Fix: premerge prints only the blocking runs.
  - Lives in: premerge.sh "checks", coordinator "Tool hygiene".
- **A dashboard refresh cost 2–3 calls per change.**
  - Fix: one `board.json` dataset holding all three boards.
  - Lives in: coordinator "Dashboard".
- **Typed timestamps drifted from the clock.**
  - Fix: read `date`, and take merge times from the merge commit.
  - Lives in: coordinator "Time".
- **A `&` inside a background command lost its completion notice.**
  - Lives in: coordinator "Tool hygiene".

## 15 Oct 2026: model-tiering retro

- **87% of cost sat in nine long sessions,** mostly cache reads of 300–700k-token contexts. Sonnet prices cache reads the same as Opus.
  - Fix: one session per work package, archived at hand-off; the next package starts fresh from the note.
  - Lives in: coordinator "Opening a session" and "Taking on tasks", steward "Finishing a package".
- **Children inherited the coordinator's model.**
  - Fix: pass `model` from a task table on every `create_session`.
  - Lives in: coordinator "Opening a session".
- **Read-heavy helper work ran on the parent's model.**
  - Fix: helpers run on the smallest model.
  - Lives in: steward "Helper agents".
- **A fresh-session routine for the sweep was tried and dropped.** Such a session starts without the repo and the session tools.
  - Fix: the routine fires into the coordinator.
  - Lives in: coordinator "Sweep timing".

## 15 Oct 2026: owner decisions

- **Review came only at the end.** The gatekeeper now advises before a plan for gated areas, and after the same failure twice.
  - Lives in: steward "Gatekeeper checkpoints", gatekeeper skill.
- **Coordinator slips.** It reported a relay before sending it, and miscounted approved PRs.
  - Fix: report only what has happened, and verify facts with premerge.
  - Lives in: coordinator "Deciding or asking".
- **A new project starts from one coordinator session,** which creates the gatekeeper, the dashboard and the routine, then opens sessions from the task list.
  - Lives in: coordinator "Bootstrap" and "Taking on tasks", `BOOTSTRAP.md`.

## 16 Oct 2026: owner decisions (Matt Pocock skills)

- **Skills that fit the workflow were not wired in.** The owner chose five changes:
  - after the same failure twice, run `diagnosing-bugs`, then send the gatekeeper the diagnosis and both attempts;
  - a gated bug-fix plan names the failing test, which the session writes first and watches fail (`tdd`);
  - on gated PRs, run `mp-code-review` against the issue or spec before asking for an OK;
  - a PreToolUse hook blocks force-push and history rewrites (adapted from upstream `git-guardrails-claude-code`, which blocks every push; ours allows a normal one);
  - the vendored skills move to upstream commit `49dd158`.
  - Lives in: steward "Gatekeeper checkpoints", gatekeeper skill, `files/dot-claude/hooks/block-dangerous-git.sh`.

## 19 Oct 2026: token retro

Every tool call and every wake re-reads the whole context. The coordinator was the largest cost, about 40% of spend, with a ~220k context and no rotation.

- **The coordinator never rotated.**
  - Fix: rotate above ~150k context tokens or once a day. The brief travels as content in the new coordinator's first prompt, because the scratchpad is per session. The coordinator's id moved out of `AGENTS.md` into one file.
  - Lives in: coordinator "Rotation", `docs/agents/coordinator.md`.
- **PR subscriptions woke the coordinator about 3 times per PR,** with ~3k tokens of boilerplate each.
  - Fix: merge on sessions' `premerge ok <sha>` reports, never subscribe, sweep every 6 h, and disable the routine while no session is live.
  - Lives in: coordinator "Wakes", steward "Report green".
- **Each dashboard refresh took several hand edits.**
  - Fix: `board.py` edits `board.json` and logs in one call; one upload and one `ArtifactData` update follow, once per owner report.
  - Lives in: `scripts/coord/board.py`, coordinator "Dashboard".
- **A blocked premerge said only "blocked".** The coordinator had to scroll the output for the reason.
  - Fix: the RESULT line names it, e.g. `RESULT: blocked (overlap: 2 code files; checks: 5 running, 1 failed)`. "RESULT: ok to merge <sha>" is unchanged.
  - Lives in: `scripts/coord/premerge.sh`.
- **Reading a session's transcript meant reading raw `list_events` output.**
  - Fix: `events.py` prints time, text and last tool call per event.
  - Lives in: `scripts/coord/events.py`, coordinator "Tool hygiene".

## 20 Oct 2026: UX coherence gate

- **Features landed in whichever screen their PR touched.** Users had to jump away and back (16 places found in one audit).
  - Fix: a UX reviewer session writes one generic project workflow (sections, completion states, Run unlocks on complete-or-warning). Once the owner approves it, every UI PR needs the reviewer's OK on its exact head, next to the gatekeeper's.
  - Lives in: coordinator "Merging", steward "UX reviewer", `docs/agents/roles.md`.

## 20 Oct 2026: glossary overlap counted as code

- **Two PRs adding entries to the same `CONTEXT.md` showed as a `code` overlap.** That blocked the merge and forced a master merge plus a ~2 h CI cycle (two cycles lost on #421 and #422).
  - Fix: `docs_only_re` also covers `CONTEXT.md` at any depth, `GLOSSARY.md` and `GLOSSARY-MAP.md`. A real git conflict still blocks, in its own check.
  - Lives in: `scripts/coord/premerge.sh`, `docs_only_re`.

- **`Integration (macos)` never got a runner (from ~13:40Z), so every premerge said "blocked (checks: 1 failed)".** The job cancelled after ~15 min with no `runner_id` and no steps.
  - Fix: premerge waives an `Integration (macos)` job that was cancelled with no runner and no steps, when `Integration (ubuntu)` succeeded on the same head, and prints a `waived` line. A macOS job that ran, failed, or was cancelled mid-run still blocks.
  - Lives in: `scripts/coord/premerge.sh`, "checks" section.

- **Two PRs touching the same generated inventory (`harness/catalogue.py`, `capability-inventory.json`) counted as a `code` overlap even when the merge was clean and every test passed.** Each one cost a master merge and a ~2 h CI cycle.
  - Fix: overlap only in those files does not block when the trial merge is clean and the semantic tests and the assistant inventory check pass on it; premerge prints a `waived` line. Any other code overlap, or any conflict, still blocks. The template has the same mechanism as `waive_overlap_re` (empty by default).
  - Lives in: `scripts/coord/premerge.sh`, `inventory_overlap_re` (template: `waive_overlap_re`).

- **2026-10-21: a macOS job sat queued with no runner, and the waiver only fires once the job is cancelled.** The PR waited on GitHub's own runner timeout with every other check green.
  - Fix: after 30 minutes queued with no runner and everything else green, the coordinator cancels that workflow run and reruns premerge, which then waives it.
  - Lives in: `.claude/skills/coordinator/SKILL.md`, "Merging" → "A blocked PR".

## 21 Oct 2026: README and append-only manifest overlaps

- **A clean overlap in `pypsa-gui/backend/harness/README.md` counted as code.** Every PR that added a section to the harness contract had to merge master and rerun ~2 h of CI, and could lose the race again to the next README PR (#479 merged master twice).
  - Fix: `docs_only_re` covers `pypsa-gui/backend/harness/README.md`. A real git conflict still blocks, in its own check.
  - Lives in: `scripts/coord/premerge.sh`, `docs_only_re`.
- **Two PRs each adding an error kind to `pypsa-gui/tool-error-kinds.json` counted as a code overlap.**
  - Fix: overlap only in that manifest is waived when neither side removes a line since the merge-base, the trial merge is clean and `tests/test_tool_error_kind_manifest.py` passes on it; premerge prints a `waived` line. A removed or edited line still blocks. The template has the same mechanism as `append_only_overlap_re` with `append_only_test_cmd` (empty by default).
  - Lives in: `scripts/coord/premerge.sh`, `kinds_overlap_re` (template: `append_only_overlap_re`).

## 21 Oct 2026: retro "code quality and implementation efficiency"

- **Seven Opus work sessions ran at 400–760k tokens of context and cost $55–124 each.** Every tool call re-reads the whole context.
  - Fix: a work session rotates past 300k context, or when a package's PR merges and more slices remain: it writes its hand-off note and asks the coordinator for a fresh session. `sessions.py` prints each session's used tokens and flags those over 300k as `ROTATE`; the sweep acts on the flag.
  - Lives in: steward "Rotation", `scripts/coord/sessions.py`, coordinator "Sweep".
- **Owner decisions reached sessions as relayed messages, and a session could not check one.**
  - Fix: `docs/agents/owner-decisions.md` holds one row per decision; the coordinator appends, briefs cite the row, and `AGENTS.md` points to it.
  - Lives in: `docs/agents/owner-decisions.md`, coordinator "Deciding or asking", `docs/agents/session-brief.md`.
- **A pending `AskUserQuestion` was lost when a worker restarted (7 times across two coordinators).**
  - Fix: every `AskUserQuestion` is also written in the turn's final reply text, in the same options form.
  - Lives in: coordinator "Sweep" step 4 and "Deciding or asking".
- **A PR sat with zero checks (#442): its base had been retargeted after the push, so no CI ran on the head.** Premerge said only "none yet".
  - Fix: when the head commit is older than 10 minutes, premerge also says to merge the base in, as a real merge commit, to trigger CI.
  - Lives in: `scripts/coord/premerge.sh`, "checks".
- **Clean code overlaps that the tests cover still cost a master merge and a ~2 h CI cycle.**
  - Fix: a code overlap is waived when the trial merge is clean, the semantic check passes and the tests that exercise each overlapping file pass. A file with no test, a conflict or a failing test still blocks, and premerge says why. The live script maps files to tests in `scripts/coord/overlap_tests.py`; the template has `overlap_tests_script` (empty by default).
  - Lives in: `scripts/coord/premerge.sh`, `scripts/coord/overlap_tests.py` (template: `overlap_tests_script`, `overlap_test_cmd`).
- **Two reads cost hundreds of thousands of characters: `pull_request_read get_files` on #491 (684k) and raw `list_events`.**
  - Fix: read a PR's file list with `git diff --stat <base>...<head>`, and a session's events only from a saved file through `events.py`.
  - Lives in: coordinator "Tool hygiene".

## 22 Oct 2026: lean coordination retro

- **Contexts outgrew their limits unnoticed.** The coordinator reached 214k in 32 minutes against a 150k rule; three sessions passed 200k because `sessions.py` flagged at 300k and sessions checked themselves every ~10 events.
  - Fix: a PostToolUse hook reads the transcript's latest usage and tells the agent to hand off at 200k (150k for the coordinator, marked by `~/.claude-coordinator`), again every +20k. `ROTATE_TOKENS` is 200k.
  - Lives in: `.claude/hooks/context-guard.sh`, steward "Rotation".
- **Session admin filled the coordinator's context.** Each `list_sessions` or `get_session` dump costs ~2.5k tokens.
  - Fix: a Haiku subagent does session admin and returns one line; `list_triggers` takes `enabled: true`; sessions send the coordinator only `premerge ok`, a review request, a question or a hand-off.
  - Lives in: coordinator "Tool hygiene" and "Wakes", steward "Messages to the coordinator".
- **Hand-off notes re-typed standing reviewer rules into every successor prompt.**
  - Fix: standing rules live in `docs/agents/review-*.md`; a note carries only live state; briefs name owner decisions by key.
  - Lives in: steward "Finishing a package", session brief.
- **Verdicts crossed with PR openings, and every verdict took a relay hop.**
  - Fix: reviewers post verdicts as PR comments; premerge.sh reads them and says whether an OK is current, carries through a clean base merge or is stale; a PR whose plan went to review opens after the plan verdicts arrive.
  - Lives in: steward "Merge gate" and "Gatekeeper checkpoints", premerge.sh "reviewer verdicts".
- **Two parties watched the same CI.** Fix: the PR's session drives CI and reports `premerge ok`; the coordinator runs premerge once at merge; `scripts/coord/ciwait.sh` is for PRs with no session.
- **`ciwait.sh` called a running macOS job "runner-less", and the coordinator cancelled it.** The check keyed on `started_at` age, which a running job also has, and a normal macOS run lasts over 30 minutes.
  - Fix: `MACOS` fires only when the job's `runner_id` is 0 (premerge's own test; a queued job has none) and it is over 30 minutes old. The check run's `status` is not used: it can read `queued` while the job is already running.
  - Lives in: `scripts/coord/ciwait.sh`.
- **2026-10-22: the owner had to approve blocked steps in each session's own window.** Auto mode decides per session, and the coordinator can't answer another session's prompt.
  - Fix (PERM-1): sessions send `PERMISSION <name>: <command> | why | reach` to the coordinator. The owner approves there, and the coordinator adds the exact pattern to `.claude/settings.json` `permissions.allow`.
  - Lives in: steward (Blocked steps), coordinator (Deciding or asking).
- **2026-10-23: a rotated coordinator opened sessions without the owner's title convention.** The convention was an owner-decisions row only, and the coordinator skill's "Opening a session" didn't mention it.
  - Fix: "Opening a session" now says to title and tag every session per the naming decision, and to retitle it when its work changes.
  - Lives in: coordinator (Opening a session).
- **2026-10-23: dashboards looked lost after every coordinator rotation.** The app lists only the artifacts a session has published or opened. Two newer dashboards were known only from the hand-off brief, and the token-usage history lived in the old coordinator's scratchpad.
  - Fix: the new coordinator opens each dashboard; the skill lists every dashboard and its refresh; any state a refresh needs is kept in the artifact, not the scratchpad.
  - Lives in: coordinator (Rotation, Dashboard).
- **2026-10-23: premerge counted verdicts embedded in reports, and unreported context appeared empty.**
  - Fix: count only a comment's first non-empty verdict line, diagnose skipped markers, and allow an optional login filter. Print `?` for unknown context and require `get_session` before rotation.
  - Lives in: premerge.sh "reviewer verdicts", `scripts/coord/verdicts.py`, `sessions.py`, and review-gk/review-ux first-line guidance (live and template copies).
- **2026-10-26: coordinator habits lived only in the coordinator's head.** Merge titles, the premerge worktree, ciwait's first-hit exit, re-OK after a push, session-opening arguments, rotation notices and tool-output overflows were learned by repetition and lost at each rotation.
  - Fix: each is now a line in the coordinator skill, in the section it belongs to; the live skill also cites the owner decisions on rotation depth, the gatekeeper split and merge authority.
  - Lives in: coordinator (Rotation, Opening a session, Merging, Tool hygiene).
- **2026-10-27: sessions rotated every 20–45 minutes at a 200k limit.** On 1M-context models about 20 builders and reviewers hit the hand-off overnight; each rotation cost a new brief, peer messages and a re-read of the same files.
  - Fix: the context-guard hook and `sessions.py` hand off at 300k for every session (owner decision USE-2); the coordinator stays at 300k.
  - Lives in: `context-guard.sh` and its test, `sessions.py`, steward and coordinator (live and template copies).
- **2026-10-27: reviewer messages were half the coordinator's wakes.** 18 of ~35 wakes in a day were OK or delta-OK messages, several for clean master merges that already carried the OK.
  - Fix: the PR comment is the verdict; reviewers message the coordinator only for a blocking NOT OK, a plan review or a ruling to relay. A clean master merge carries the OK, so reviewers skip it and builders don't ask (owner decision RETRO-QUIET-1).
  - Lives in: review-gk, review-ux (verdict paragraph) and steward "Report green" (live and template copies).
- **2026-10-27: capacity sat idle and briefs were hand-built.** One of four builders was building while the dashboard listed 44 Ready rows; one of them (a Ready issue "blocked by" a needs-triage one) was offered to the owner and could not open. The coordinator's standing rules were re-copied by hand into each rotation's brief, and one hand-built merge title ended in "PLACEHOLDER".
  - Fix: `frontier.py` reads the issue headers (status, blockers, tier, gate) and the open-PR and session lists, and prints the frontier and each issue's dashboard stage; Sweep gains a Capacity step against a builder target; the standing rules moved into the coordinator skill so the rotation brief carries live state only; `brief.py` fills the session brief and appends the standard paragraphs and the "Stay out of" list (owner decision RETRO-FRONTIER-1).
  - Lives in: `scripts/coord/frontier.py`, `scripts/coord/brief.py`, coordinator (Sweep, Rotation, Opening a session, Merging, Dashboard, Tool hygiene), `docs/agents/session-brief.md` (live and template copies).
  - Added the same day (owner decisions RETRO-COST-1, DASH-2H-1, TOKENS-DAILY-1): plan verdicts go from the reviewer straight to the builder, so the coordinator hears only of a disputed NO-GO or a standing ruling; builders send no status updates; a builder with only CI and premerge left above 150k context hands off with `ci-only <pr> <sha>`; dashboards refresh on their own routine (costly ones once a day) and rotation hands over every routine.
  - Lives in: steward (Gatekeeper checkpoints, Driving a PR, Messages), review-gk, review-ux, coordinator (Wakes, Rotation, Dashboard, Tool hygiene), live and template copies.

## 27 Oct 2026: retro "JSON-chain cost" (owner decision RETRO-COST-1)

- **PRs that added assistant tools had to merge one at a time.** Each later PR merged master, reran three `--write` generators and re-drove ~2 h of CI, often for a fresh reviewer OK. One day's tokens put about $60 into it. A `git merge-tree` replay of every chain merge since 13 Oct showed `catalogue.py` itself never conflicted. The conflicts were in committed generated JSON (inventory 7, control matrix 6, route parity 5), in shared hand-written JSON (route-parity declarations 5, error kinds 1), and in counts or lists every PR edited (a coverage doc, a known-gaps list, 5 each).
  - Fix: nothing generated is committed; each `--check` builds in memory and keeps every semantic guard. Shared hand-written JSON takes one `.d/` fragment file per PR, the `doc/release-notes.d` pattern, merged by a loader that fails on duplicates. A declaration whose route a tool now serves passes as stale, and the coordinator's sweep prunes it with one command. A git merge driver was rejected: GitHub's merge and "update branch" ignore custom drivers, and union merges corrupt JSON.
  - Lives in: `pypsa-gui/backend/smoke/json_fragments.py`, `smoke/prune_stale_declarations.py`, `scripts/coord/premerge.sh` (`kinds_re`, `tool_list_vitests`; the append-only kinds waiver is gone), coordinator "Sweep" and "A blocked PR". In the template, prefer fragments to `append_only_overlap_re` and `waive_overlap_re`.
- **#766 turned master red through a frontend test that reads the tool list.** Premerge ran only backend tests for a catalogue change.
  - Fix: a change to the tool list or the error-kind manifest also runs the ChatPanel tests that read them on the trial merge.
  - Lives in: `scripts/coord/premerge.sh`, `tool_list_re` and `tool_list_vitests`.
- **2026-10-28: lettered issue files never reached the frontier.** `frontier.py` matched only `NN-`, so about a dozen `04b-`, `05a-`, `06a-` issues were skipped by the frontier, `--stages` and the Feature progress dashboard (grid-to-process 12a had to be renumbered 18).
  - Fix: the number is kept as written (`04b`), `Blocked by 04b` and `Blocked by 04, 06a` parse, plain-numbered output is unchanged; test in `tests/test_coord_frontier.py`.
  - Lives in: `scripts/coord/frontier.py` (live and template copies).

## 29 Oct 2026: retro "hand-off churn" (owner decision RETRO-1029-1)

- **Reviewer briefs lowered the hand-off to 250k by hand.** Eight sessions rotated in one pass, and every rotation re-read the same files (sessions also start at 75–80k).
  - Fix: briefs keep "Hand off at 300k" (USE-2) for builders and reviewers alike; never lower it per brief.
  - Lives in: coordinator (Opening a session), live and template copies; `session-brief.md` already said 300k.
- **Notification wakes were 32% of tool-result chars.** Each read carries a fixed ~2.5k-char preamble; new-id messages and status messages each caused a wake.
  - Fix: a rotated session's new id goes only to the sessions that send it work, folded into the next message due anyway; builders send only `premerge ok <sha>`, questions, PERMISSION requests and hand-offs; reviewers message only for a blocking NOT OK, a disputed NO-GO or a ruling.
  - Lives in: coordinator (Rotation), steward (Messages to the coordinator), review-gk and review-ux (live and template copies).
- **Each `subscribe_pr_activity` cost a 13k-char wake.** A builder driving a stack subscribed to every PR.
  - Fix: subscribe only to the PR whose CI you are driving now; run `scripts/coord/ciwait.sh 118 <pr>` in the background for the rest.
  - Lives in: steward (Driving a PR, step 3), live and template copies.
- **Reviewers read code inline.** Two reviewers pulled 112k and 142k chars of `git show`/`git diff` (single outputs to 24k) with no subagent calls; builders that delegated reads stayed small. 13 full-size screenshots cost ~15k tokens.
  - Fix: read `git diff --stat` first, then one hunk or file at a time capped with `| head -c 6000`; whole-file or cross-file reads go to an Explore subagent that returns file:line findings; open screenshots downscaled to at most 1000 px wide.
  - Lives in: review-gk (Review setup), review-ux (Review setup), live and template copies.

## 30 Oct 2026: rotate past 300k only when real work remains (owner decision ROTATE-TAIL-1)

- **A near-done session rotated.** AS-02 hit 301k with one failing CI shard left; the fresh session re-read the issue, code and CI log, which can cost more than finishing (rotation breaks even after ~10–15 turns at the smaller context).
  - Fix: past 300k, finish a short active tail (a master merge, or an already-diagnosed small fix) first; a CI-only tail still goes `ci-only` to the coordinator, because a CI wait outlives the 1 h cache and each wake re-writes the whole context.
  - Lives in: steward (Rotation), live and template copies.

## 30 Oct 2026: retro "coordinator speed" (owner picked 1–3)

- **premerge linked `node_modules` to itself in a worktree.** Run from the coordinator's wt-pm worktree, `$root` is that worktree, so the frontend tests failed with "Cannot find package 'vitest'" and a green PR (#957) showed `blocked`.
  - Fix: link from the main checkout (`--git-common-dir`), and say so when it has no `node_modules`.
  - Lives in: `scripts/coord/premerge.sh` (this project's copy only; the template's premerge has no frontend step).
- **Reviewers couldn't reach builders.** A gatekeeper with a NOT OK had no builder id and relayed every ask through the coordinator, costing a coordinator wake per relay.
  - Fix: steward ends each PR body with `Session: <id>`; review-gk and review-ux send a NOT OK's asks to that id; premerge prints the line under "builder session" and flags a missing one.
  - Lives in: steward (Driving a PR, step 1), review-gk, review-ux, premerge.sh (live and template copies).
- **Two packages ran on the same files.** LC-37 and LC-38 both changed the adequacy campaign and loop runners; the second needed a hand master merge and a delta re-review (one 60–80 min CI cycle).
  - Fix: `brief.py --files <likely files>` prints `OVERLAP` and exits 3 when an open PR changes one of them.
  - Lives in: `scripts/coord/brief.py`, coordinator (Taking on tasks, Open), live and template copies; test `tests/test_coord_brief.py`.

## 1 Nov 2026: super-agent ideas (owner picked all three)

- **A builder messaged an archived coordinator and stalled ~4.5 h.** It read `coordinator.md` while the rotation PR was unmerged, then fell back to a card in its own window.
  - Fix: the brief carries the coordinator id literally (`brief.py --coordinator`, default the caller's id); a failed send re-reads `coordinator.md` on origin/master and retries; the outgoing coordinator stays live until the id PR merges and the new one tells every live session.
  - Lives in: `scripts/coord/brief.py`, session-brief, steward (opening paragraph), coordinator "Rotation"; test `test/test_coord_brief.py`.
- **A blocked session could sit unseen for hours.**
  - Fix: the 2-hourly dashboard routine lists sessions `requires_action`/`blocked` over 30 min (`sessions.py --blocked-over`) and the coordinator brings their question to the owner.
  - Lives in: coordinator "Wakes" and "Blocked-session watchdog", `scripts/coord/sessions.py`.
- **Every reviewer message passed through the coordinator.** DeepSeek's thread subscription (later events go straight to the subscribed worker) cut router tokens ~27%.
  - Fix: reviewers and builders message each other directly; the coordinator hears only `premerge ok`, hand-offs, owner questions, held disagreements and PERMISSION requests; verdicts stay PR comments.
  - Lives in: steward "Messages to the coordinator", review-gk, review-ux, coordinator "Merging".

## 5 Nov 2026: frozen contract snapshot outside the trial merge

- **A frozen-contract test ran only on each PR alone.** `test_assurance_contracts.py` compares the live assurance contracts with a committed snapshot, but premerge's semantic tests did not run it. A PR adding a profile or changing a checked tool's schema passed on its own head while another merged PR moved the inputs, leaving master's snapshot stale.
  - Fix: the snapshot test joins `semantic_tests`, and `semantic_re` covers every module the snapshot is built from (`harness/calculations`, `*_calculations`, `assurance_scope`, `assurance`, `effects`, `catalogue`), plus the contracts module and snapshot themselves.
  - Lives in: `scripts/coord/premerge.sh` `semantic_re` / `semantic_tests`; template premerge.sh comment above `semantic_re`.

## 5 Nov 2026: coordinator startup retro (owner picked three)

- **The coordinator opened its id PR on a self-named branch.** The session's own branch was unused, and agents cannot delete branches, so the stray one went to the owner.
  - Fix: at start the coordinator writes its session branch into `~/.claude-coordinator`. The git hook blocks a coordinator push that would create any other remote branch, and still allows pushes to an existing PR branch or a tag. Own PRs go on that branch one at a time.
  - Lives in: `.claude/hooks/block-dangerous-git.sh` and its test, coordinator (top, Rotation), live and template copies.
- **A rotation brief misreported the board.** It said the board already showed six new sessions; the published file had none, and a merge landed after the brief's master SHA.
  - Fix: `board.py --list` prints the open-PR and session rows without writing; the brief pastes that output and stamps `git rev-parse origin/master`.
  - Lives in: `scripts/coord/board.py`, coordinator "Rotation" step 1, live and template copies; test `test/test_coord_board.py`.
- **The done-Status format lived only in `frontier.py`.** Marking issues done meant reading the script to learn that "pending" in a done Status keeps it open.
  - Fix: `docs/agents/issue-tracker.md` gives the format `Status: done (#<PR>[; note])` and the "pending" rule.
  - Lives in: `docs/agents/issue-tracker.md`, live and template copies.

## 6 Nov 2026: implementation-speed retro (owner picked four)

- **Contract failures were found by the ~2 h CI, not before the push.** Route disposition, route parity, control matrix, assurance shapes: each ran in seconds locally and cost a push plus 2–3 reviewer re-OKs.
  - Fix: a pre-push script runs lint, the tests mapped to the changed files, a fixed cross-cutting contract set and the diff guard; a missing tool is a FAIL, never a PASS. Steward: green before every push.
  - Lives in: `scripts/coord/prepush.sh` (this repo's example; each project writes its own), steward step 3; test `test/test_coord_prepush.py`.
- **Surviving mutants were the most common gatekeeper NOT OK** (4 of 9): a dropped filter, a dropped factor, a boundary flip, a `+ 0.0` fold.
  - Fix: `mutants.py <src> <test>` mutates only the diff's changed lines, runs one targeted test per mutant under a timeout in its own process group, and restores the file (a sidecar backup survives SIGKILL). The builder lists survivors in the PR body; the gatekeeper starts from them but still mutates the guards.
  - Lives in: `scripts/coord/mutants.py`, steward "Gatekeeper checkpoints", `docs/agents/review-gk.md`; test `test/test_coord_mutants.py`.
- **Mechanical review asks had no check.** Python-repr quotes in user-visible text got two UX NOT OKs; the coordinator re-typed the stale-`refs/pull/N/head` workaround per run.
  - Fix: a ratchet that fails ADDED `!r}` lines outside logging calls (CI job and prepush; `# repr-ok: <reason>` escapes); `PREMERGE_HEAD_REF` in premerge.sh.
  - Lives in: `scripts/coord/repr_guard.py`, `.github/workflows/repr-guard.yaml`, premerge.sh, coordinator "Merging".
- **Big PRs multiplied re-OK rounds** (+5352 lines: 4 NOT OK, 16 OK comments; +4397 lines, 25 commits).
  - Fix (owner decision PR-SIZE-1): one reviewer area and about 1,500 changed lines per PR, excluding generated files, shots and fixtures; a plan GO names the slices.
  - Lives in: steward "Gatekeeper checkpoints", `docs/agents/review-gk.md`, `docs/agents/session-brief.md`.

## 10 Nov 2026: token-use retro (owner decision RETRO-1110)

Eight sessions reached 300k context in 75–120 minutes. The causes were full-size screenshots, Playwright against slow pages, mutant logs, long single-file reads and a pre-push check that took 11–30 minutes.

- **Sessions read big files whole, one slice at a time, and ran reviews and mutant runs in their own context.**
  - Fix: the brief's Context budget says to get a file:line map from an Explore subagent, read line ranges several per call, aim for under 120 turns to the first PR, and run reviews, mutant runs and long log reads in a subagent that returns a short summary. "Hand off at 300k" is unchanged.
  - Lives in: `docs/agents/session-brief.md`.
- **The pre-push check took 11–30 minutes and hung once after lint passed.** The tests mapped from the changed files had no time limit, and the fast contract checks ran after them.
  - Fix: the fixed contract set runs first, and each mapped step is stopped at a wall-clock cap (`PREPUSH_MAPPED_CAP`, default 600 s). A cut-off step prints `CUT` and does not fail the push, because CI runs those tests; a test failure already in its output still fails.
  - Lives in: `scripts/coord/prepush.sh` (this repo's example), steward step 3; test `test/test_coord_prepush.py`.
- **Sessions addressed a reviewer or coordinator id that had rotated**, or re-read `coordinator.md` by hand to find it.
  - Fix: `whois.py [role]` fetches the base branch and prints each role's current session id.
  - Lives in: `scripts/coord/whois.py`, steward (opening paragraph), coordinator "Tool hygiene"; test `test/test_coord_whois.py`.
- **Each full-size screenshot cost several thousand tokens every time it was loaded.**
  - Fix: `shots.sh <image>...` writes `<name>.small.<ext>` with the longest side at 800 px, and sessions read only that file.
  - Lives in: `scripts/coord/shots.sh`, `docs/agents/session-brief.md`, coordinator "Tool hygiene".
- **A hand-off note pasted into a brief passed through the coordinator's output a second time.**
  - Fix: `handoff.py <start> <end> <out>` copies the note from the session's transcript into a file.
  - Lives in: `scripts/coord/handoff.py`, coordinator "Opening a session"; test `test/test_coord_handoff.py`.
- **An owner question card closed when a notification arrived or the worker restarted.**
  - Fix: after a dropped card the coordinator asks in the reply text only, recommended option first, and takes the owner's typed answer.
  - Lives in: coordinator "Deciding or asking".

## 10 Nov 2026: session start size (owner decision RETRO-1110)

- **Every session started at 82–89k tokens before any work, and 98–99 % of tokens are cache reads**, so cost is turns × context. About 67k of the start was tool schemas; the skill list was ~5k, AGENTS.md ~1k, the brief ~2k. The SessionStart hook adds nothing: its output never enters the context.
  - Fix: `permissions.deny` in `.claude/settings.json` names the tools no procedure calls (cloud-environment, credential, computer-folder and webhook tools of `claude-code-remote`; `Workflow`, `ScheduleWakeup`, the plugin and skill suggestion tools, `SendUserFile`, `ListAgents`). A denied tool's schema is not sent at all. `skillOverrides: "user-invocable-only"` hides unused bundled and claude.ai skills from the model and keeps `/name` for the owner.
  - Measured with one-turn Haiku probes (`create_session`, then `get_session` `context_usage.used_tokens` read from outside after the turn; inside its own turn a session reads 0): 82.6k on the base branch, 61.5k with the deny list, 58.1k with the skills hidden too.
  - Before adding a deny entry, grep the steward, coordinator and reviewer procedures for the tool. The coordinator needs `Artifact` (~8k) and the session and trigger tools, and project settings cannot differ by role, so those stay loaded for builders.
  - Lives in: `.claude/settings.json`, live and template copies.

## 13 Nov 2026: coordination retro (owner decision RETRO-1113-1)

- **Role ids reached master hours late.** Three rotations waited on a docs PR that also carried status edits and conflicted; dead ids stayed in `whois.py`'s source, and sessions messaged archived reviewers.
  - Fix: a role-id change is its own one-file PR, merged in the same sweep; status sweeps go in a separate docs PR.
  - Lives in: coordinator "Rotation", steps 2 and 4.
- **A capped pre-push hid a contract failure** (the mapped step was cut; CI found a registry test 1 h 40 min later).
  - Fix: an uncapped registry step runs when routes or the catalogue change, and a CUT line names the files it skipped.
  - Lives in: the project's pre-push script (`scripts/coord/prepush.sh` in the home repository; not templated), test `test/test_coord_prepush.py`.
- **One background ciwait per PR was fragile and wake-heavy** (limit deaths, one restart per PR after a container restart).
  - Fix: `ciwait.sh --board` watches every board PR in one process, run with Monitor.
  - Lives in: `scripts/coord/ciwait.sh`, coordinator "Tool hygiene"; test `test/test_coord_ciwait.py`.
- **Frontier inputs and task stages were hand-built**, and a listed session outranked an open PR.
  - Fix: `inputs.sh` writes both input files from the board; an open PR beats a listed session in `--stages`; `tasks.py` applies stages and merge notes.
  - Lives in: `scripts/coord/inputs.sh`, `frontier.py`, `tasks.py`; coordinator "Sweep" (Capacity) and Dashboard.
- **Session-admin tool results (2–8k tokens each) landed in the coordinator's context.**
  - Fix: session admin always goes through the Haiku subagent.
  - Lives in: coordinator "Tool hygiene".

## 17 Nov 2026: parallel-session retro (RETRO-PAR-1)

- **Every shared file blocked a package, though premerge waives docs overlap.** `frontier.py` and `brief.py` kept their own idea of overlap, so packages queued behind PRs that only touched docs.
  - Fix: the waiver regexes live in one data file, `waivers.conf`, read by `premerge.sh`, `frontier.py` and `brief.py`; docs overlap prints as `soft`, code overlap as `overlap`/`OVERLAP`, and `brief.py` exits 3 only on a hard one.
  - Lives in: `scripts/coord/waivers.conf`, `premerge.sh`, `frontier.py`, `brief.py`.
- **A Sonnet subagent spawned each session at 50-60k tokens against ~1.5k inline**, and "Stay out of" ran ~3k characters per brief.
  - Fix: `spawn.py <brief-file>` prints the `create_session` arguments and the coordinator calls it itself; "Stay out of" is one line per open PR (top areas) and one line of live session titles.
  - Lives in: coordinator "Opening a session", `scripts/coord/spawn.py`, `brief.py`.
- **Small script faults cost sweeps.** `inputs.sh` died on a PR with no merge base; `brief.py --stream X` exited on a missing template block; `whois.py` needed code for each new reviewer; `tasks.py` printed "no row" for new issues; `frontier.py` listed issues a live session or a HOLD decision held.
  - Fix: `inputs.sh` leaves that PR out and carries on; a missing stream block warns; `whois.py` builds roles from the labelled lines of the role files; `tasks.py` adds a row for a new issue; `frontier.py` matches a session's `doing` text to the issue id (tag, `<effort> NN/MM`) and lists `HOLD-...` decisions' issues under `--held`.
  - Lives in: `scripts/coord/inputs.sh`, `brief.py`, `whois.py`, `tasks.py`, `frontier.py`.

## 17 Nov 2026: registry fragments (retro package RETRO-FRAG-1)

- **Central registry files serialised feature PRs.** On 17 Nov four open PRs edited the write-surface lock-policy table, and three each the route chat-disposition table, the LC-06 family manifest, `chat_tools.py` and `routers/chat.py`; `not_via_chat.py` blocked a business-case PR. Every new route or tool added a row to the same lists.
  - Fix: each per-route and per-tool registry takes the error-kind `.d/` fragment pattern. A PR adds its own `<branch>.json`; the loader puts the hand-written rows first, then the JSON base, then the fragments in file-name order, refuses a key defined twice (so a fragment cannot override a reviewed row), and every existing check runs on the merged table. Loaders landed first with no row moved; the existing rows migrate later, in a PR timed when few PRs are open.
  - Lives in: `pypsa-gui/backend/smoke/json_fragments.py` (`extend`, `extend_items`), the registries' `.d/` folders and READMEs, steward "Release note" (live and template copies), `pypsa-gui/backend/harness/README.md`.


## 27 Nov 2026: code registries take per-entry modules (RETRO-FRAG-1, issue 02)

- **A registry of code (schemas plus handlers) still serialised PRs after the JSON registries took `.d/` fragments.** Every new chat tool added a block to `harness/catalogue.py` and to `services/chat_tools.py`. Code does not fit a JSON fragment.
  - Fix: one module pair per tool or family. A schema module holds data only and imports only a small builders module; a handler module sits beside it. Both are discovered at import, an explicit `ORDER` fixes the position, and the merge refuses duplicates, clashes and unpaired modules with both module names. The merge must run before anything wraps the handler table. A family moved out of the monolith is spliced back at its old position, and a digest script shows the move left the provider payload and the dispatch tables unchanged. A frozen build has to list the discovered modules itself. `overlap_tests.py` maps each fragment to the registry tests, so an overlap in a fragment is waived only when those tests pass.
  - Lives in: `pypsa-gui/backend/harness/tool_fragments.py`, `harness/catalogue_tools/`, `services/chat_dispatchers/`, `smoke/tool_registry_digest.py`, `scripts/coord/overlap_tests.py` and `premerge.sh` (project-specific; the template's copies leave these regexes empty), steward step 2 (live copy only).


## 30 Nov 2026: faster CI loop and coordinator tooling (retro of 30 Nov)

- **A lost serial test run cost a session's progress.** te 09 and 12 lost a serial 111-file run with its container; te 18 needed four sessions.
  - Fix: an affected-tests runner starts the tests that name or import the changed files in parallel pytest processes (no pytest-xdist), in the background, and writes one line per test file to `.scratch/<branch>/affected-tests.txt`. A builder commits the file with WIP, so a successor reads it after a rotation.
  - Lives in: `scripts/coord/affected-tests.py` (reference repo), steward step 3, README `mutants.py` row.
- **A reviewer OK went stale on commits that touch nothing the reviewer gates.** #2151 waited on a UX re-OK for non-UI commits.
  - Fix: `verdict_carries` also carries an OK when every non-merge commit after it changes no file in that reviewer's required set; premerge prints `carries (no <who>-gated file changed)`. A hand-resolved conflict still needs a re-OK. The template's premerge reads the required set from `PREMERGE_GK_RE` / `PREMERGE_UX_RE` (empty: everything gated).
  - Lives in: `scripts/coord/premerge.sh`, coordinator "Merging" item 2, steward step 5.
- **An order-dependent test turned CI shard 2 red on three PRs.**
  - Fix: pre-push reruns the affected tests once in random order (a shuffle plugin, no pytest-randomly) and prints the seed.
  - Lives in: reference repo `scripts/coord/prepush.sh`, `pytest_shuffle.py`.
- **Coordinator tooling cost tokens.** "Stay out of" named top-level folders, `handoff.py` kept message framing so joined notes read badly, and retiring a session took a `get_session` and a retitle.
  - Fix: `brief.py` names each open PR's files (first 6, then "+N") and no longer warns about a missing stream block; `handoff.py` strips the framing and indent; retiring a session is one `archive_session` call (the board row holds the title).
  - Lives in: `scripts/coord/brief.py`, `scripts/coord/handoff.py`, coordinator "Tool hygiene".

## 2 Dec 2026: "all success" before the main workflow has created its checks

- **`premerge.sh` and `ciwait.sh` reported green on a head whose main Test workflow had created only the quick checks** (#1947, #1949, 24 Nov 2026). A matrix of later jobs appears in stages, so "no check pending" held for a while.
  - Fix: `ci_required.py` names the check runs a head must have: "Changes", then "GUI backend" and "GUI frontend" once Changes exists (a skipped job still has a check run). Both scripts treat a missing one as not ready and print `not created yet: ...`; the READY/FAIL/RESULT lines are unchanged. Adapt the names in `ci_required.py` to the project's workflow.
  - Lives in: `scripts/coord/ci_required.py`, `premerge.sh`, `ciwait.sh`.
- **Pre-push did not run a test that imports a module under another name.** `workflow_tools.py` maps only to `test_workflow_tools*.py`, so `test_exact_frame_json_parity.py` was skipped.
  - Fix: an explicit `EXTRA_TESTS` table in `overlap_tests.py` (reference repo; the template has no `overlap_tests.py`), covered by `tests/test_coord_ci_required.py`.
  - Lives in: reference repo `scripts/coord/overlap_tests.py`.

## 2 Dec 2026: the new coordinator rebinds the routines itself (ROUTINE-AUTO-1)

- **The owner rebound the sweep routine by hand at rotations.** `update_trigger` cannot repoint a routine to a new session, a `create_trigger` copy was sometimes refused, and coordinators fell back to asking the owner.
  - Fix: Rotation step 3 makes the new coordinator recreate both routines and disable the old ones as part of taking over; it tells the owner only when a create is refused.
  - Lives in: coordinator skill, Rotation.

## 2 Dec 2026: screenshot size

- **Full-size screenshots committed under `.scratch/` bloated the repo and cost context every time a session loaded one.**
  - Fix: builders commit only the `.small` copy (longest side 800 px); the full-size image stays in the builder's scratch. A guard fails a PR that adds or changes any other PNG under `.scratch/`, checking only the PR's own files so old images stay. It reads the PNG header, so it needs no image library; a byte cap fails because a `.small` copy of a small image can be larger in bytes than its source.
  - Lives in: steward step 2, UX reviewer rules, `.github/scripts/shots_guard.py` in the Guards job (reference repo; owner decision SHOTS-SMALL-1).

## 2 Dec 2026: must-read docs grew until they dominated context (RETRO-TOKENS-1)

- **Cache reads were ~97% of tokens, and long-lived sessions carried big docs on every turn.** The chat-harness README had grown to 200 KB (~50k tokens) of per-feature reference behind an "AGENTS.md: read it first" pointer; the gatekeeper rule file to 72 KB of rulings from both review areas.
  - Fix: a must-read doc holds only what every reader needs (the contract, the shared rules) plus a one-line index; per-feature or per-area material moves to its own file, read only when the change touches it. A CI guard caps each must-read file's bytes, so it cannot regrow: the fix for "over cap" is another split, not a higher cap.
  - Lives in: reference repo `.github/scripts/doc_size_guard.py` (Guards job), `pypsa-gui/backend/harness/docs/`, `docs/agents/review-gk-a.md` / `review-gk-b.md`.

## 9 Dec 2026: a skipped check let a contract break through

- **A test that compares with a frozen base commit skipped in the shallow clones CI and the gate use.** A change passed both and turned master red.
  - Fix: the test fetches the base commit itself and fails, not skips, when `CI` or `PREMERGE` is set; `premerge.sh` exports `PREMERGE=1`.
  - Lives in: `scripts/coord/premerge.sh`. A skip that guards a gate should fail under CI.

## 15 Dec 2026: retro: packages ran past the context limit with one PR merged (RETRO-1215-1)

- **Two multi-PR packages hit the 300k context limit after one PR; a mutant run stopped twice with no output; local ruff differed from CI's pin; a `pixi.toml` change failed CI on a stale lock.** Brief labels were also cut mid-word and listed finished sessions.
  - Fix: a package of Size M or larger, or with 2+ PRs, is briefed one PR per session (`brief.py --prs N`) and the session hands off at the PR boundary (steward, Rotation); `brief.py` cuts labels at word boundaries and drops finished sessions; `mutants.py` flushes each line and takes `--budget <seconds>` (prints `partial: N of M`), and `premerge.sh` prints `mutants: none reported` for a gated PR with no survivors section; the pre-push check installs the ruff version from the pre-commit config once and runs that binary; it fails a `pixi.toml` change without `pixi.lock`, and a dispatchable workflow regenerates a branch's lock (steward: merge master afterwards, since a `GITHUB_TOKEN` push starts no CI).
  - Lives in: `scripts/coord/brief.py`, `mutants.py`, `premerge.sh` (the pre-push check and lock workflow are project-specific), the steward skill, Rotation and CI steps.

## 19 Dec 2026: a generated file's overlap restarted CI three times (REGISTER-OVERLAP-1)

- **Parallel PRs each regenerated one committed, generated register, and premerge treated every overlap in it as untested code.** One PR was blocked three times, each a ~2 h CI restart.
  - Fix: a generated file whose generator has a `--check` mode gets its own waiver: overlap confined to the generator and its outputs passes when, on the clean trial merge, the `--check` and the generator's tests pass. frontier and brief read the same regex from `waivers.conf` and print it as `soft`.
  - Lives in: `scripts/coord/waivers.conf` (`register_overlap_re`), `premerge.sh` (the register section). The template has no generated register, so it keeps the pattern as this note; copy the live section when a project gains one.

## 22 Dec 2026: coordinator rotation retro

- **Finished sessions rode into every brief.** About 130 "to archive" rows reached `sessions-issues.txt`, so each new builder's "Stay out of" named dead sessions.
  - Fix: `brief.py` leaves "to archive" rows out; `inputs.sh` keeps them, because `frontier.py` reads the same file to see that a package is taken. Retiring a session also drops its row with `board.py --remove-session`, once the package's issue says done or its PR is merged.
  - Lives in: `scripts/coord/brief.py`, coordinator "Tool hygiene".
- **Rotation passed state as retyped text.** The successor wrote back out a ~5k-token brief, then replayed board edits its predecessor never uploaded.
  - Fix: the outgoing coordinator uploads the board and the state file as assets on the board artifact, and the successor downloads them.
  - Lives in: coordinator "Rotation", step 2.
- **The builder count was a judgement.** "8/8 building" was 3 building and 5 landing, so a free place went unused.
  - Fix: `board.py --count` splits the Build rows into building, landing (`doing` names an open PR), held and done.
  - Lives in: `scripts/coord/board.py`, coordinator "Sweep" step 4.
- **send_message went through a subagent.** 14 one-line sends cost 60k subagent tokens.
  - Fix: `send_message` runs inline. Only calls that return big JSON go to Haiku.
  - Lives in: coordinator "Tool hygiene".
- **Hand-offs named directories.** A directory in `brief.py --files` overlapped every open PR under it, and a package was held.
  - Fix: the hand-off note gains a `Likely files:` line of paths, and `brief.py` warns on a directory.
  - Lives in: steward "Finishing a package", `scripts/coord/brief.py`.
- **Finished sessions stayed in the owner's session list.** About 135 of 170 unarchived sessions were done, so the owner could not see what was building.
  - Fix: the coordinator archives a session in the turn it learns the session is finished, and every final report ends "DONE, safe to archive".
  - Lives in: coordinator "Sweep" step 2.
- **The coordinator was replaced 13 times in about three days**, each time with an id PR, a message to every session and routines to rebind.
  - Fix: one permanent coordinator that compacts. A capped memory file comes back through a SessionStart hook after each compaction, and a PreCompact hook tells the summary what to keep. Whatever grows lives in issue files, decisions, rulings and the board. Hook output over 10,000 characters is dropped from the context, so the file is capped at 9,000.
  - Lives in: coordinator "Compaction" and `RECOVERY.md`, `.claude/hooks/coordinator-now.sh`, `context-guard.sh`.
- **26 of 121 merges changed only the id file, and shared reviewers reached 300k within minutes.**
  - Fix: fixed role titles, looked up when sending; one reviewer per PR.
  - Lives in: coordinator "Reviewers", steward "Messages to the coordinator".
- **Sessions were archived without a check for unpushed work.**
  - Fix: `cleanup.py` names a session as safe only when its record says `unpushed_work: false`.
  - Lives in: `scripts/coord/cleanup.py`, coordinator "Sweep" step 2.
- **A model the owner had ruled out stayed in the model table as an exception.**
  - Fix: the table lists only allowed models and applies to subagents and scheduled tasks too; the session brief repeats it.
  - Lives in: coordinator "Opening a session", `session-brief.md` "Context budget".
- **Work stopped overnight on questions the owner would have answered with the recommended option.**
  - Fix: an away mode that only the owner switches on: the coordinator takes its recommended option, logs each choice and lists them when the owner is back.
  - Lives in: coordinator "Away mode".
- **The coordinator said a PR had every review when one was missing or on an older head (twice in a day).**
  - Fix: `gates.py` lists the missing reviews and checks on the current head; it is run before any such statement.
  - Lives in: `scripts/coord/gates.py`, coordinator skill.
- **Reviewers never woke because builders had taken every place, and nothing reported it.**
  - Fix: reviewers get a free place before builders, and the coordinator checks that a messaged reviewer is connected.
  - Lives in: coordinator "Reviewers before builders".
- **An owner's answer in chat contradicted a written skill, and only the coordinator knew.** OKs carried over commits that touched no reviewed file, in the steward skill and in `premerge.sh`.
  - Fix: only a clean base-branch merge carries an OK. A decision that changes a rule is checked against the skills and scripts (`grep` the rule's words) before it is announced.
  - Lives in: steward "Report green", `premerge.sh` `verdict_carries`.
- **Sessions handed over at 300k after 5 to 30 minutes of work.** Each successor needed a new brief, a place on a full platform and new ids in every message; on one day about half of all sessions opened were successors.
  - Fix: a session stays open for its package and compacts by itself. It keeps a notes file and checks it against GitHub before any push or verdict. The context-guard hook now asks for the notes file, not a hand-off.
  - Lives in: steward "Compaction", coordinator "Sweep" step 2, `.claude/hooks/context-guard.sh`, `sessions.py`, `brief.py`, `session-brief.md`.
- **Every builder ran on the largest model, so tokens went into work a smaller one can do.**
  - Fix: builders start on the mid-size model and reviewers stay on the largest one. A builder gets the largest model only with a named reason. A builder at work finishes its PR first, because a switch in mid-package costs more than it saves.
  - Lives in: coordinator "Opening a session", model table.

## 24 Dec 2026: four ways to use fewer tokens (APPROVAL-CARRY-1, MERGE-ONCE-1, FEW-MESSAGES-1, COMPACT-TRIAL-1)

- **Approvals were renewed without a finding.** 19 of 20 verdicts on one PR were OKs.
  - Fix: an OK carries over merges without hand work of the base branch or a prepared batch, and over notes and screenshots under `.scratch/`. A script decides and names what to review again.
  - A batch name proves nothing (any session can push it): a head that merged a batch waits until that batch is on the base branch, whatever its OKs say.
  - Lives in: `scripts/coord/carries.py` (premerge and gates.py), steward step 5, review-gk, review-ux.
- **Batches were merged into branches too often**, and each merge restarted CI and asked for reviews.
  - Fix: a builder merges a batch only when the merger names it, just before the change lands.
  - Lives in: steward "Merging master into a PR", coordinator "Merging".
- **Every message made the coordinator re-read its whole history.**
  - Fix: the coordinator hears only of decisions, blockers, wrong results found elsewhere and finished packages; one message holds everything.
  - Lives in: steward "Messages", coordinator "Wakes".
- **Long histories are paid for again on every turn.**
  - Fix, as a trial: the builders' model compacts at 200k (`modelSettings` in `.claude/settings.json`); compare how often its changes are sent back and what they cost.
  - Lives in: `.claude/settings.json`.

## 24 Dec 2026: a PR that lands in a batch ran its own full test as well (OWN-RUNS-1)

- **Every push to a batch member queued a full test that the batch's test repeats, and the coordinator cancelled those runs by hand.**
  - Fix: the label `lands-in-batch` skips the main test workflow at its first job (batch branches `claude/batch-*`, master, scheduled and manual runs never skip); putting it on ends the run a push just started, taking it off starts one. A skipped check reads as green, so `premerge.sh` blocks with "own tests skipped, needs the batch's full test" and `ciwait.sh` prints UNTESTED; a skipped run never stands in for one that ran, a failure stays a failure, and a cancelled run that was later run again and passed counts no more.
  - Lives in: reference repo `.github/workflows/test.yaml`, `scripts/coord/premerge.sh`, `ciwait.sh`.

## 22 Dec 2026: one full test run per batch (BATCH-TEST-1, CI-FULL-1, GATE-FILES-1)

- **Every push ran the full suite, and most runs were cancelled by the next push.**
  - Fix: a push runs the tests its files affect. Approved PRs are merged onto one batch branch, and the full suite runs once there.
  - Lives in: `batches_only` in `premerge.sh`, `batch_check.py`, coordinator "Merging".
- **The members of a batch were checked by hand, under one waiver for the whole batch.** Nothing would have caught a head that moved or an OK that was withdrawn.
  - Fix: a script reads each member's verdicts on the exact SHA in the batch, and a waiver names one member.
  - Lives in: `batch_check.py`.
- **The list of files that decide what may merge stood in two scripts, and they differed.**
  - Fix: one list, used by both. It covers the agent settings, the hooks and the template copies as well.
  - Lives in: `gate_files.py`.
- **A PR that changed only tests needed no review, although its tests decide what later PRs pass** (TEST-REVIEW-1).
  - Fix: a test file or `pixi.lock` needs the gatekeeper's OK, also on its own.
  - Lives in: `gate_files.py`.
- **The rule named the folders that need a review, so a file anywhere else needed none.**
  - Fix: every file needs the gatekeeper and a second pass, and the exceptions are named: tests in the test folders, and notes by file type.
  - Lives in: `gate_files.py`.
- **The merge check ran from a checkout that test runs share.**
  - Fix: it takes its scripts from the base branch into a folder of their own, and the tests run in their own repository and home folder, without the caller's environment.
  - Lives in: `premerge.sh`.

## 29 Dec 2026: history and wake-ups were most of the cost (COMPACT-ALL-1, QUIET-NEWS-1, SONNET-NEXT-1)

- **Rereading history was about 45 % of the cost and writing it into the cache 36 %, against 19 % for answers (about 8 hours, 28 to 29 December).**
  - Fix: every model in use compacts at 200k, and the context guard asks for the notes file from 130k. A builder on the stronger model ends after its open PRs, and the next package opens fresh on the cheaper one.
  - Lives in: `.claude/settings.json`, `.claude/hooks/context-guard.sh`, steward "Compaction" and "Finishing a package", coordinator "Opening a session".
- **The coordinator sent 98 messages, 77 of them saying no answer was needed, and each woke a session.**
  - Fix: a message only when the receiver has to act now; the rest is a dated line in one news file that a session reads when it next has work.
  - Lives in: steward "Messages", coordinator "Wakes", `session-brief.md`.

## 29 Dec 2026: Security was asked after the fact (SECURITY-ASK-1)

- **The merge check asked for a security review only on gate files, so whether other code needed one was a judgement someone had to remember, and several changes landed before it was made.**
  - Fix: a change at a trust boundary (by path, or by the words on added and removed lines; unreadable counts) blocks without a SECURITY verdict; "no review needed" is a verdict only Security writes. Replay the rule on your own past verdicts before turning it on, and measure how many PRs it names. It finds places, not data flow. Set your own paths and words in `boundary.py`.
  - Lives in: `boundary.py`, `gate_files.py`, `gates.py`, steward "Report green", `session-brief.md`.

## 29 Dec 2026: batches waited for each other (two side by side)

- **A batch had to hold the current base branch, so each one waited about 1.5 hours for the full run of the one before.**
  - Fix: a batch built on the head of an earlier batch passes once that one has landed, if a merge base has the base branch's tree and every first-parent commit of the base branch the batch does not hold merges into it as its own tree. The last condition covers a run that started before a commit and its revert. Git errors block. A shallow clone fetches its history first and blocks if some is still missing: the merge script's own shallow fetch makes every clone shallow, so that alone may not block, and reading around the cut was not enough, because with two merge bases git joins them from an older commit when the cut hides a newer one. Decide it from git alone: no lookup of which PR landed is needed.
  - Lives in: `batch_check.py`; the base branch's own run is checked by hand before the second landing.

## 29 Dec 2026: a wait for a batch that will never land

- **A pull request waited for a closed batch.** It had merged another open change's old head, which the closed batch held too, so the merge check asked for a landing that could not happen.
  - Fix: no wait when the batch's own pull request is closed without a merge and the head holds none of the batch's own commits. No OK carries over a closed batch's merge. When GitHub can't be asked, the wait stays.
  - Lives in: `carries.py`; the coordinator skill, "Merging".

## 30 Dec 2026: a batch and the pull requests its members stand on

- **A member can hold another open pull request's commits.** The merge check read each member's reviews from the member's own pull request, and did not ask which other open pull requests the batch brought along.
  - Fix: a batch member that holds another open pull request's commits needs that one in the batch too, or landed first. When GitHub can't list the open pull requests, the batch blocks.
  - Lives in: `batch_check.py`, whose docstring says which pull request a shared commit belongs to; the coordinator skill, "Merging".

## 31 Dec 2026: another tool can go on (HANDOVER-1)

- **Plans, verdicts read halfway and measurements lived in containers and in one session's notes**, so no other tool could have gone on.
  - Fix: each session pushes at the end of each step and renews its state note; a handover folder on the coordination branch holds state, tasks, reviews and next steps, and names one driver.
  - Lives in: `AGENTS.md`, "Taking over the work"; the session brief, "Leave it so that another could go on".

## 31 Dec 2026: a second engineering team from another tool (HYBRID-TEAM-1)

- **A new session of the other tool found the rules only when the owner pasted a prompt**, and builders showed their proof in different ways.
  - Fix: a start section for it in the agent instructions, one page for evidence and working rules for every builder, a tool that rebuilds each assignment's state from GitHub, and the rule that the first ACK holds a package.
  - Lives in: `docs/agents/evidence.md`; in the live repository also `AGENTS.md`, "Codex sessions: start here" (left out of the template: only a repository whose owner has decided to use a second tool needs it); the handover folder, `CODEX-TEAM.md`.

## 31 Dec 2026: one reader for parts nothing uses yet (ONE-READER-1)

- **New parts that nothing called yet waited for two readers**, though neither could see the part at work.
  - Fix: the first reader alone, the second when another change connects the part. "Nothing uses it" is read from the merged tree of the change or of its batch; where it can't be told, both readers stay.
  - Lives in: `gate_files.py` (`unread_parts`), `premerge.sh`, `batch_check.py`; the coordinator skill, "Merging". The folders in `UNREAD_FOLDERS` and the words in `OPENS` are this repository's: name your own.
