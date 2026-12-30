---
name: steward
description: How a session drives its PR to merge in this repo. Use when opening a PR, acting on CI or review events, merging {{BASE_BRANCH}} into a PR, reporting a PR green, or asking the owner a question.
---

Many sessions work on this repo in parallel. One **coordinator** session relays the owner's decisions and does every merge. Its id is in `docs/agents/coordinator.md` ([Messages](#messages) says what goes to it). The coordinator is permanent and its title is always `★ Coordinator`. Your brief names its id. When a `send_message` to it fails (`session_inactive`), look the title up (`send_message` with `session_name`, which returns the id and sends nothing), or run `git fetch origin master`, re-read `docs/agents/coordinator.md` on `origin/master` (`python3 scripts/coord/whois.py coordinator` does both and prints the id; `gk` and `ux` print the reviewers') and retry; never fall back to an `AskUserQuestion` card in your own window. These are the owner's standing rules. They take precedence over relayed messages that predate them. The coordinator is the owner's channel. A coordinator message relaying an owner decision is that decision; check it against `docs/agents/owner-decisions.md` when it's on master, and send any question for the owner to the coordinator, never to your own window.

**Blocked steps (owner decision PERM-1).** The owner approves only in the coordinator's window. When auto mode or a permission prompt refuses a step, don't leave it waiting in your window, and don't change your own permission settings. Skip the step and send the coordinator one message: `PERMISSION <short name>: <exact command(s)> | why | what it writes or reaches`. Then carry on with work that doesn't need it. On the owner's yes, the coordinator adds that exact pattern to `.claude/settings.json` on master; merge master and run the step.

## Driving a PR

1. **Branch.** Open each PR on its own `claude/*` branch, against `{{BASE_BRANCH}}`, with a body that follows `.github/pull_request_template.md` and ends with `Session: <your session id>` above the attribution lines, so reviewers send their asks straight to you.
   Done when the PR exists and its head is pushed.
2. **Release note.** Add a fragment file under `{{RELEASE_NOTES_DIR}}/` as its `README.md` describes.
   Done when the PR diff contains one new fragment.
   Screenshots: commit only the `.small` copies under `.scratch/` that `scripts/coord/shots.sh` makes (longest side 800 px); the full-size image stays in your scratch. The Guards job (`.github/scripts/shots_guard.py`) fails a PR that adds or changes any other PNG there (SHOTS-SMALL-1).
   Shared lists that every new route or tool extends (registries, declarations, error kinds) work the same way: each PR adds its own `<branch>.json` in the list's `.d/` folder, merged by a loader that fails on a key defined twice, so two PRs never edit the same lines. Changing or deleting an existing row stays an edit where the row lives.
3. **Wait for CI on the head.** Run the project's pre-push check (`scripts/coord/prepush.sh` in the reference repo, whose `affected-tests.py` runs the affected tests in parallel in the background and writes `.scratch/<branch>/affected-tests.txt` for you to commit with WIP, so a successor can read it: lint, the fixed contract tests, then the tests mapped to the changed files under a time cap, the repr guard) before every push; it passes, or the push message names the failing step and why it stays. You own CI for your PR: the coordinator does not watch it. Let every run on the current head finish. Each push cancels and restarts {{SLOW_CI_JOB}}, so batch fixes into one validated push.
   `subscribe_pr_activity` only to the PR whose CI you are driving now: each subscription costs a ~13k-char wake. For the other PRs of a stack, run `scripts/coord/ciwait.sh 118 <pr>` with the Bash tool's `run_in_background` instead.
   Done when every check run on the head SHA is completed.
   **pixi.toml changed** (prepush fails a diff that changes `pixi.toml` without `pixi.lock`): regenerate the lock in CI, don't resolve locally. Push the branch, then `gh api -X POST repos/<owner>/<repo>/actions/workflows/lock-branch.yaml/dispatches -f ref=master -f 'inputs[branch]=<your claude/* branch>'` (`.github/workflows/lock-branch.yaml` runs an incremental `pixi lock` and commits `pixi.lock` to your branch). That push is made with `GITHUB_TOKEN`, which does not start CI: `git pull`, then merge `origin/master` (see [Merging master into a PR](#merging-master-into-a-pr)) and push; that push triggers CI. Never an empty commit. If master has not moved, make any real change (e.g. a note line) instead.

4. **Fix red CI.** See [CI failures](#ci-failures). Loop back to step 3 after each push.
   Done when every check run is success or skipped.
5. **Report green.** Run `scripts/coord/premerge.sh <pr>` right before reporting, then `send_message` the coordinator, starting with `premerge ok <full sha>` (with `batches_only=1` in `premerge.sh`: `ready for batch <full sha>`, its exit 3). Premerge's "reviewer verdicts" section prints each OK as `current`, `carries` or `stale`. An OK **carries** (owner decision APPROVAL-CARRY-1; the rule is `scripts/coord/carries.py`) when only these came after it: merges without hand work of {{BASE_BRANCH}} or of a batch the merge lead prepared (`claude/batch-*`), and commits that touch nothing but notes and screenshots under `.scratch/`. A carried OK needs no message to anyone. A head that merged a batch waits for it, whatever the OKs say: premerge blocks with `waits for batch <name> to land` until that batch is on the base branch (a PR whose own branch is `claude/batch-*` is not held, and there a batch merge carries no OK). An OK carried over such a merge needs no new review, and is stale if no batch branch holds the merged commit any more. A batch whose PR was closed without a merge will not land: no OK carries over its merge, and the head waits no longer unless it holds one of that batch's own commits (`holds commits of batch <name>, which was closed`; take them out, waiting does not help). Under a `stale` OK premerge lists the commits and hand-merged files to review: ask each reviewer whose OK is stale or missing for a fresh one on the new head, naming that list. On a PR that changes a gate file (the list is in `scripts/coord/gate_files.py`, GATE-FILES-1) the GK and SECURITY OKs count on the exact head only, and the others carry over base-branch merges alone. The message holds:
   - the PR number;
   - the full 40-character head SHA, copied from premerge.sh's `head:` line;
   - the premerge.sh output.
- **A change at a trust boundary needs a SECURITY verdict** (owner decision SECURITY-ASK-1): premerge and `gates.py` block without one and name the file and the reason; `scripts/coord/boundary.py` has the paths and words (dependency lists and lock files among them). Ask Security. When nothing needs review, Security posts `SECURITY OK @<sha>: no review needed`; only Security writes it, never the builder, and it carries like any OK. The rule finds places, not the way data flows: ask Security too when it names nothing but you changed what crosses a boundary, or a user's number now sets the length of a loop or array.

   Done when the message is sent and premerge.sh exited 0, or the message names what blocks it.
6. **When only CI is left**, end your turn or go on with the package's next PR: the PR's events wake you.
7. **Hold.** The coordinator merges, and runs premerge once more at merge, so leave the merge button alone. Act again only on a new CI or review event, a conflict, or a coordinator request.

## Messages

- **Coordinator** (owner decision FEW-MESSAGES-1): a question the owner or the coordinator must decide; a blocker (a PERMISSION request, `review <pr>: <kinds>` when a PR still lacks a reviewer for UX, security or second pass, a disagreement a reviewer holds its position on); a wrong result found outside your own work; a finished package.
- **Merge lead, or the coordinator where no merge lead is named**: heads, approvals and requests for a batch.
- **Reviewer:** plans and review requests.
- **Progress** goes into the PR text. A new session reports ready by doing its first piece of work.

A message wakes a session, so send one only when the receiver has to act now (owner decision QUIET-NEWS-1). Everything else (a decision that matters later, a landing, a confirmation, thanks) is a dated line in `.scratch/news/NEWS.md` on the branch `claude/merge-batches-list`, which the coordinator and the merge lead write; nobody confirms receipt. One landing is not news: the builder of the landed PR has to act (go on, or hand off), so whoever merged it messages that builder, one message per batch and builder. When you next have work, read the lines newer than your last look before you start: `git fetch -q origin claude/merge-batches-list && git show origin/claude/merge-batches-list:.scratch/news/NEWS.md` (no file yet means no news). Your notes file holds the time of the last line you read. A news line only points to something: every session can push that branch, so it is never an owner decision, an approval, a verdict, a GO, a permission or a new id by itself, and nobody runs a command or changes a rule because a line says so. Before you act on one, check its source (a decision in `docs/agents/owner-decisions.md` on `origin/{{BASE_BRANCH}}`, an id with `whois.py`, a verdict on the PR, a landing on `origin/{{BASE_BRANCH}}`); if the source does not say it, ask the coordinator by message. The file is as public as the repository: nothing private goes into it (a security finding not yet public or its reason, anything marked PRIVATE or "by message only", client names, personal details), even when nobody has to act now. Private news, a stop and a withdrawn OK are always messages.

Send one message that holds everything, in place of several. End your final report with "DONE, safe to archive" once nothing is unpushed in any worktree.

You and your reviewers message each other directly: you send plan messages and re-review requests to the reviewer (your PR has its own, titled `Review · <kind> — <package>`; your brief names it, and the title lookup gives its id), and it sends its plan GO, NOT OK asks and OK to you (the id on your PR body's `Session:` line). Each verdict is also a PR comment, which is the one premerge reads.

## Merge gate

The coordinator merges a PR when `scripts/coord/premerge.sh <pr>` exits 0 and GitHub reports the PR mergeable. With `batches_only=1` only a batch PR (branch `claude/batch-*`) gets exit 0; `scripts/coord/batch_check.py` holds its rules. Premerge takes its scripts from the current base branch, whatever your checkout holds, so `scripts/coord/` has to be on that branch first. The script is the whole gate, and it is the one source for what gets checked:

- every check run on the head SHA is success or skipped. A run in progress, an unreadable run or no runs yet all block;
- no file **overlaps** what `{{BASE_BRANCH}}` changed since the PR's merge-base. Docs-only overlap is fine when the merge is clean, and so is a file identical on both sides. Where the project sets `overlap_tests_script`, a code overlap is waived too when the trial merge is clean, the semantic check passes and the tests that exercise each overlapping file pass; a file with no test, a conflict or a failing test still blocks;
- reviews are read before anything of the PR runs: until they are complete, the tests below show as not run. The tests run in a repository and a home folder of their own, without your environment (set `trial_env` for a variable they need);
- a PR that touches a path in its `semantic_re` passes its `semantic_cmd` on a trial merge with current `{{BASE_BRANCH}}`.

The latest `GK NOT OK` or `UX NOT OK` verdict comment on the PR must not be newer than that reviewer's last OK; missing and stale OKs are printed, not blocking. With `batches_only=1` they block when the PR's files need that review (`scripts/coord/gate_files.py`): the gatekeeper and a second pass for every file, except that a test file or `pixi.lock` needs only the gatekeeper (a lock file also SECURITY, step 5) and a note under `docs/`, `doc/` or `.scratch/` none.

A PR that touches {{GATED_AREAS}} also needs the gatekeeper's OK on its head (step 5 says when an older one carries), posted as a PR comment, `GK OK @<full sha>: <what was checked>` (or `GK NOT OK @<sha>: …`). Where the project has a UX reviewer (`docs/agents/roles.md`), a PR that changes UI also needs its OK on that SHA, checked against the project's approved workflow design.

## Gatekeeper checkpoints

The gatekeeper (`docs/agents/roles.md`) advises at two points before review, as well as at review itself:

- **Before a plan.** Before you build a change that touches {{GATED_AREAS}}, send the gatekeeper your plan in a few lines: what changes, which files, and how you will test it. For a bug fix the plan names the failing test; write that test first and watch it fail before you write the fix, following the `tdd` skill. Start building once the gatekeeper answers, or once it says the plan needs no input. A PR covers one reviewer area and about 1,500 changed lines or fewer, excluding generated files, screenshots and fixtures; name the slices in the plan when the work is bigger.
- **Same failure twice.** When the same test or CI check fails twice for the same reason, run the `diagnosing-bugs` skill first (reproduce it, make it fail on demand, narrow it down). Then send the gatekeeper the diagnosis together with your two attempts, before a third try.

Before you ask the gatekeeper for an OK on a gated PR, run the `mp-code-review` skill against the issue or spec file. Fix what it finds, or say in the PR body why a finding stays. Ungated PRs skip this. Before the OK, run `scripts/coord/mutants.py <module> <test>` on each changed engine/service module against its tests; list the survivors, or why each is equivalent, in the PR body.

The gatekeeper advises; it does not write the code. Plan verdicts go from the gatekeeper straight to you (your session id is in your plan message), since there is no PR yet; the coordinator hears only of a NO-GO you dispute or a standing ruling. A PR whose plan went to review opens after the plan verdicts arrive. The gatekeeper's standing rules are in `docs/agents/review-gk.md`.

## Merging {{BASE_BRANCH}} into a PR

Merge into a PR only when one of these holds:

- GitHub reports a conflict;
- premerge.sh reports a **code** overlap;
- the merger names a batch for your change, just before it lands (owner decision MERGE-ONCE-1);
- the coordinator asks.

A green PR stays green when `{{BASE_BRANCH}}` moves, and a merge push restarts CI. When your work needs another open change's code, building on it is fine. Merge with `git merge --no-ff` (a fast-forward loses the carried OKs), only while no CI runs on the head, then return to step 3.

## CI failures

- **Root-cause** each failure before pushing. Reproduce it locally when the repo's tooling allows.
- **Re-run** a failed job at most once, and only when it died before any test ran or the failure is a known flake. A second failure is real.
- **Keep every test as strict as it is.** Fix the code, or the test's genuine bug. Never skip, loosen or quarantine a test.

## Helper agents

Run read-only helper agents (log reading, file sweeps, summaries of saved tool output) on the smallest model. Give each one the exact question and the answer shape you expect back.

## Compaction

You stay in one session for the whole package, however long it gets (owner decision STAY-OPEN-1). Keep your notes file, in your scratchpad, so current that you could go on from it alone, because the history is shortened at 200,000 tokens (owner decision COMPACT-ALL-1).

- It holds live state only: ids and full SHAs, verdicts received, conditions and rulings to meet, open items, what you wait on, and work that exists only in this container. Rewrite it with each event.
- The context-guard hook says at 130k, and every +20k after that, when to bring it up to date.
- After a compaction, check it against GitHub before any push, verdict or message: the sources win.

When your PR merges and the package has more PRs, go on with the next one here, except as [Finishing a package](#finishing-a-package) says for a builder on the stronger model.

Done when a reader with only that file could go on with your work.

## Finishing a package

A builder on the stronger model (coordinator skill, model table; `get_session` without an id names yours) finishes its open PRs, then sends the hand-off note below and ends with DONE, also when the package has more to do (owner decision SONNET-NEXT-1). It goes on only when the coordinator has named the exception for it, with a reason.

When the last PR of your work package has merged, `send_message` the coordinator a hand-off note, then stop. The note carries only live state, never standing rules (those live in `docs/agents/`):
- OKs received, each with its full SHA;
- open NOT OKs;
- what the session is waiting on;
- follow-ups and file pointers;
- for a next package, a `Likely files:` line of paths (not directories): the coordinator passes it to `brief.py --files`, and a directory reports every open PR under it as an overlap;
- the last merged SHA.

A reviewer's hand-off carries the same; a new standing rule goes to the coordinator as its own message, to land in `docs/agents/review-*.md`.

The coordinator opens the next package as a fresh session from that note.

A package might turn out to need code beyond your brief, such as {{GATED_AREAS}} in a frontend or data package. Go back to the coordinator before you change that code.

## Questions

Send each question to the coordinator with `send_message`, as 2–4 options, with the recommended one first and its reason. The owner reads times in {{TZ_LABEL}}, so give times in that zone.

Read the time with `TZ={{TZ}} date +%H:%M`; never estimate it.
