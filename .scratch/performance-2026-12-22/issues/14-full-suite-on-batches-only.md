# Run the full GUI backend suite only on a batch PR

Status: claimed; partly done (#3086), checked 2026-12-30; left: The list of files needing merge-rules review and Security on the exact version leaves out helper files the browser journeys depend on, so a change weakening a journey check is treated as ordinary code.
Type: task
Owner decisions: CI-FULL-1, BATCH-TEST-1, GATE-FILES-1

Every push to a pull request starts 8 backend shards, the QA job and two browser journeys, and GitHub runs 40 of our jobs at once. The full suite moves to one batch PR that holds several reviewed PRs. Every other push runs the tests its files affect.

## Plan

- **Batch.** A pull request whose head branch starts with `claude/batch-` and whose head repository is this one, both from GitHub's event data and compared only in an expression. No label, no `pull_request_target`, no new permission. One PR alone is a batch of one.
- **Always full:** batches, pushes to master, the schedule and manual runs. A manual run's check is called "GUI backend (manual run)" and does not count for a merge.
- **Every other push:** Unit, Gridspine, frontend, Integration and route parity as before, plus "GUI backend (affected tests only)" in 1 to 4 jobs. It follows imports 3 levels up for gridspine files, always runs prepush's fixed contract tests, lists each changed file with its number of tests, and warns where there is none.
- **Gate.** A member PR gets "ready for batch", never "ok to merge". `scripts/coord/batch_check.py`, called by premerge, checks the batch: every first-parent commit since master is a clean automatic merge of master or of the current head of an open, fully reviewed PR.

## Gatekeeper conditions

Requirements only; the reasons are in the review thread.

- **B1.** A frontend-only PR must not lose its browser journeys. Every suite that moves to full runs is required when its inputs changed, and "not run" must not read as passed. Test: premerge refuses a frontend-only member PR.
- **B2.** On a batch PR the 8 shards, QA and both journeys always run, whatever the path filter says, and premerge does not accept a "not run" name on a batch head.
- **B3.** Evidence comes from the same workflow run as the accepted "GUI backend", and that run's event is `pull_request`. Tests: a manual run on the same head is refused, and so is a mix of two runs.
- **B4.** `batch_check.py` reuses premerge's own verdict rules for each member: a newer NOT OK blocks, GK and UX are required by the member's own files, and waivers are printed. An OK counts on the member's exact head, or carried across a clean master merge whose tree equals `git merge-tree`. Each member PR is open, targets master, and its head matches when read from GitHub at check time.
- **B5.** The merge passes the head SHA that premerge checked, and it is a merge commit, not a squash. Both are written in the steward and coordinator skills.
- **B6.** Member PRs have their own "ready for batch" result: quick checks green, verdicts current, no conflict, and the words "not mergeable alone". It must not exit 0 as "ok to merge".
- **B7.** `test.yaml` has `permissions: contents: read`, and `batch_check.py` refuses fork members unless Security agrees otherwise.
- **B8.** The affected-tests job fails when a selected test fails, when selection crashes, or when a selected file collects nothing. A changed file with no test is listed in the job summary. Deleted files count as changed.
- **B9.** GATE-FILES-1: `.github/workflows/**` and `scripts/coord/**` always need a GK OK.
  - a. `gk_gated` covers both folders, and the test-file exemption does not apply to them.
  - b. The rule covers its own files: `premerge.sh`, `ci_required.py`, `verdicts.py`, `batch_check.py` and `waivers.conf`. Test each by name.
  - c. `--no-renames` wherever the file list feeds this rule. Test a deletion and a move out.
  - d. An OK goes stale when a later commit changes one of these files. `verdict_carries` uses the same function; test it.
  - e. The merge lead runs premerge from a checkout of current master, never from the PR or batch branch; it takes `scripts/coord` from current master itself. Write that in the steward and coordinator skills.
  - f. Update the "Required reviews" comment in `premerge.sh`, the template copy and `docs/agents/owner-decisions.md` (GATE-FILES-1 amends STRUCTURE-1).

Roll-out: this PR lands as the live batch of one, and its member PR is the live refused member. Its gate files are checked by hand for the GK OK, because master's premerge does not ask for one yet.

- **B10** (added later, decided by the coordinator). A later merge never cancels a Test run on master, whether that run is in progress or still waiting. Each master run gets its own concurrency group; pull requests keep cancelling their old run. Test: pin the concurrency block for master and PR runs. After the merge, show two merges close together whose master runs both finish.

## Security conditions

Trigger: the branch name, not a label.

- **S1.** test.yaml gets a `permissions:` block: `contents: read`, plus `pull-requests: read` for the path filter.
- **S2.** A batch never merges on the name "(not run: no backend input changed)" alone. Either the full suite always runs on a batch, or premerge works out from its own git diff that no backend input changed.
- **S3.** premerge accepts "GUI backend" only from the Test workflow's pull_request run on the current head: latest attempt, completed, success. Missing, skipped, cancelled, or a second check of that name that is not green blocks.
- **S4.** batch_check.py runs from the merge lead's own master checkout, never from the batch. Each commit since master has exactly two parents. The second parent is a commit already in master, or exactly the current head of an open PR against master. The tree equals `git merge-tree`. It runs again right before the merge, and the merge names the exact head SHA.
- **S5.** Approvals count only from an allowed login, and the script stops if no list is set. A member from a fork blocks unless the merge lead names that PR.
- **S6.** `SECURITY NOT OK` newer than the last `SECURITY OK` blocks a member. A member that touches the gate needs a GK OK and a SECURITY OK on its exact head: `.github/**`, `scripts/coord/**`, `.gitattributes`, `pytest.ini`, `conftest.py`, `tests/_shard.py`, `tools/check_shards.py`, the affected-test selector, and the test tasks in `pixi.toml`.
- **S7.** The batch PR may skip its own GK or UX OK only for files covered by members that passed S5 and S6. A waiver names the member PR it is for.
- **S8.** Test selector: read names with `git diff -z`, keep only existing files under the test folder that match the test pattern, and pass them after `--`. If the selector fails, the job fails. An empty selection must not look like a passed test run.

Tests: a fork PR with a `claude/batch-` branch name; a direct commit in a batch; a hand-resolved merge; a member whose head moved after approval; a verdict from another login; a member with a newer SECURITY NOT OK; a changed file whose name starts with `-` or holds a line break or `$(...)`.

## Settled by the coordinator

For gate files (the list in S6) the GK and SECURITY OKs count only on the member's exact head. For everything else an OK carries across a clean master merge.

## Comments

**2026-12-22, gatekeeper, plan GO with conditions.** B1 to B10 and S1 to S8 still apply.

1. Every gate file a member changes must land exactly as it was on that member's reviewed head (`git merge-tree` of current master and the batch head); for `pixi.toml` the tasks are compared. Otherwise block, naming file and member.
2. A batch commit has exactly two parents. The member PR is open, against master, not a batch, and the only such PR with that head. Read at check time and again right before the merge.
3. Only a clean master merge carries an OK (OK-FRESH-1). A tests-only or docs-only commit after the OK makes it stale.
4. A newer NOT OK of any of the four kinds blocks, on a member and on the batch PR. No waiver lifts it.
5. The gate list also covers the template copies of the scripts and the template journeys' helper files. `gates.py` shows SECURITY as required for a gate file, and says that reviews may be needed when only the contents can tell. An unreadable list blocks.
6. `gates.py` and premerge share one rule for which files need which review, tested on the same file lists.

**Security, early review.** S1 to S8 hold. The list covers more test configuration files. S9: a file moved out of a reviewed folder still needs its reviews, and one that master edits and the PR moves away is an overlap; a test for each.
