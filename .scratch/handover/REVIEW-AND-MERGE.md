# Reviews, merging and roles

With Claude, about 20 to 30 sessions work side by side: one coordinator, three leads, reviewers, and a builder per piece of work. One tool alone can do the same by playing the roles one after another (last section).

The full rules are on master. This page only sums them up:

| File on master | Holds | Only for Claude Code |
|---|---|---|
| `.claude/skills/steward/SKILL.md` | How a builder brings a PR to master | session messages, `subscribe_pr_activity`, compaction, "archive" |
| `.claude/skills/coordinator/SKILL.md` | Sweeps, tasks, **Merging** | opening and archiving sessions, dashboards, wakes, usage |
| `docs/agents/session-brief.md` | First message to a builder | the id fields; the rest is a good task brief for any tool |
| `docs/agents/review-gk.md`, `review-gk-a.md`, `review-gk-b.md`, `review-ux.md` | What reviewers check | nothing, except session ids |
| `docs/agents/coordinator.md` | Ids of the sessions | all of it |
| `docs/agents/owner-decisions.md` | Every owner decision with its key, such as `BATCH-TEST-1` | nothing. Search it by key, don't read it whole; the newest rows may still wait in a PR (see `MASTER-STATUS.md`) |

## Roles

| Role | Is responsible for | Gets | Gives | May not |
|---|---|---|---|---|
| **Owner** | Goals, what users see, costs, rules, moved results | Questions with 2 to 4 answers, one recommended; before and after tables | Decisions | - |
| **Coordinator** | Gives out tasks, asks the owner, records decisions, keeps the board | Owner messages, questions of builders | Tasks, `NEWS.md`, owner rows | Build or review; decide what is the owner's |
| **Planning lead** | Order of the calculation tasks (A and B in `plan.md`), answers builders' plans | Specs, reports | Issue files, orders, "go" on a plan | Merge |
| **Page lead** | Orders for all pages (C and D in `plan.md`), nothing of today's app left out | Approved design, `functions.tsv` | One written order per page | Start pages before the owner approved the design |
| **Merge lead** | Batches, landing order, engine revision numbers | PRs with all approvals | Live batches, `LIST.md` | Change a member's code; land without `premerge.sh` |
| **Builder** | One task: plan, code, tests, release note, PR | Issue file, brief | A PR per slice, its state note | Merge; approve itself; push once its PR lies in a batch |
| **GK, first reviewer** | Is it right? One per PR, by area (below) | PR, issue, decisions | `GK OK` or `GK NOT OK` with all points at once | Write the code |
| **Second pass** | Reads the code again from zero, looks for what GK missed | The same, after GK | `SECOND PASS OK / NOT OK` | Rely on GK's reading |
| **Security** | Changes where outside data comes in: routes, uploads, stored files, rights, keys, assistant tools, new packages | PRs that `scripts/coord/boundary.py` names | `SECURITY OK / NOT OK` | Write open faults into the public repository |
| **UX** | Today's pages: words, flow, Guided and Expert agree | PRs with a screen | `UX OK / NOT OK` | - |
| **Finance** | Money, prices, investment case | PRs that move a money figure | `FINANCE OK / NOT OK`; signs `GK OK` where it is the only first reviewer | - |
| **Design check** | New pages against the approved pictures and `design-rules.md`; takes UX's place there and signs `UX` | First page PR on | `UX OK / NOT OK` | - |
| **Two test users** | A beginner in Guided and an engineer in Expert: can they do the job? For rebuilt pages, beside the design check | The running page | A list of what stops them | See the code first |

First reviewers and their borders. One per PR, the one whose area it is; an engine and app PR may have one for each half:

| First reviewer (GK) | Area | Not theirs |
|---|---|---|
| **App** | Server, assistant and its tools, projects, result pages | figures of the engines |
| **A, A2, A3: engine** | Reliability method, outage data, sizing loops, integrated design, templates' calculation, limits and reserves | grid studies, money |
| **GridSpine: grid and physics** | Load flow, short circuit, frequency, harmonics, relays, imports and exports for other grid tools. Checks units, signs and limits against a calculation by hand or an outside tool | money, pages |
| **Finance** | Prices, money years, investment case, cost per MWh or kg | |
| **Merge rules** | Every gate file (`scripts/coord/gate_files.py`) | everything else |

Second pass has the same split: app, engine and grid, merge rules.

## Which reviews a change needs

`python3 scripts/coord/gates.py <pr>` prints it.

| Change | Needs |
|---|---|
| Code | GK and second pass |
| Only tests or `pixi.lock` | GK |
| Only notes (`.scratch/`, `docs/`, `doc/`; not `docs/agents/`) | nothing |
| A screen (`pypsa-gui/frontend/src/`) | also UX; on rebuilt pages the design check signs as UX, and the two test users try it |
| Money | also Finance |
| A trust boundary (`scripts/coord/boundary.py` has the places) | also Security; "no review needed" may be written by Security only |
| A gate file: workflows, `scripts/coord/`, hooks, agent instructions, test settings | GK merge rules **and** Security on the exact version, second pass, and the owner's yes to that version |

## How a verdict is written

A comment on the PR, by an account named in `PREMERGE_REVIEWER_LOGINS`. The first line decides; `<sha>` is the full 40 characters of the version that was read:

```
GK OK @<sha>: what was checked
GK NOT OK @<sha>: what must change
SECOND PASS OK @<sha>
SECURITY OK @<sha>: no review needed
UX OK @<sha>
FINANCE OK @<sha>
```

`gh api repos/MLHaoChang/pypsa-eur/issues/<pr>/comments -f body='…'` posts it. All points come at once; the last verdict of each kind counts. "Looks good" or a GitHub approval counts for nothing.

## What cancels an approval

`scripts/coord/carries.py` decides, not a person (APPROVAL-CARRY-1). After the approved version, only these keep it good:

- a clean merge of master, or of a batch the merge lead built, without any hand work;
- commits that touch only notes and pictures under `.scratch/`.

Everything else needs a new look, at the new part only: any other commit, a conflict solved by hand, a fast-forward instead of `--no-ff`. For gate files only clean merges of master count, and GK and Security must name the exact version. A PR that contains a batch waits until that batch is live; if the batch was closed, its approvals don't carry over that merge. The script lets Finance's OK stand on any later version; ask Finance again when money code changed.

RENEW-PART-1 (only the reviewer who asked looks again) was tried and is **not** in use.

## How they talk

| Channel | For |
|---|---|
| **PR comments** | Verdicts. First line exactly `GK OK @<full 40-character sha>: what was checked` or `GK NOT OK @<sha>: points`. The merge check reads only this |
| **Issue files** `.scratch/<feature>/issues/NN-*.md` | What to build, "Done when", `Status:` line (`docs/agents/issue-tracker.md`) |
| **`docs/agents/owner-decisions.md`** | Owner decisions, one row each, cited by key |
| **`.scratch/news/NEWS.md`** (this branch) | News for all, newest first; nobody confirms |
| **`.scratch/merge-batches/LIST.md`** (this branch) | Batches |
| **Orders** `.scratch/integrated-tool-2026-12-31/orders/`, `page-orders.md` and branch `claude/page-lead-orders` | What exactly a builder of one task builds |
| **State notes** `.scratch/handover/work/<branch-slug>.md` on the work branch | Goal, done, next step, open questions, how to test |
| **Session messages** (Claude Code only) | Only when the other must act now |

## Life of a task

| Step | Who | Done when |
|---|---|---|
| 1. Issue file: what, done when, waits for, reviewers | Planning or page lead | `Status: ready-for-agent` |
| 2. Give it out: nothing in its files is open elsewhere (`open-changes.md`, `PRS.md`) | Coordinator | Builder has it; `data/state.json` says so |
| 3. Plan, at most one page: what changes, which files, which test fails today | Builder | Lead and first reviewer said go |
| 4. Build in slices of about 1,500 changed lines; test first; release note in `doc/release-notes.d/` | Builder | `scripts/coord/prepush.sh` passes; PR open |
| 5. Reviews: GK, then second pass, and the others side by side. NOT OK: builder fixes, the same reviewer reads the new part | Reviewers | `gates.py <pr>` says nothing is missing |
| 6. If a result moves: before and after table for every template | Builder, coordinator | Owner said yes |
| 7. Batch and full test | Merge lead | `premerge.sh` says `ok to merge` |
| 8. Live: note in `LOG.md`, issue `Status: done (#PR)`, next task | Merge lead, coordinator | `TASKS.md` shows it as live |

## Batches

A single PR runs only the tests its files touch, and is never merged alone. Approved PRs are tested together, once, in full:

1. Take approved PRs in the landing order: about 8 PRs or 5,000 lines, up to 8,500 lines for PRs that build on each other. Two PRs that change the same gate file can't share a batch, unless one contains the other.
2. From current master: `git switch -c claude/batch-<number>`, then `git merge --no-ff <approved sha>` for each PR. A conflict leaves that PR out; its builder merges master in.
3. Push, open a PR named `Merge batch N: #1 #2`. The full test takes about 2 hours. Nobody pushes to a member now. Give members the label `lands-in-batch`.
4. Green: `scripts/coord/premerge.sh <batch-pr>` from a checkout of master. On `ok to merge <sha>`: `gh api -X PUT repos/MLHaoChang/pypsa-eur/pulls/<batch-pr>/merge -f merge_method=merge -f sha=<sha>`.
5. Red: the PR at fault leaves, the rest go into a **new** batch branch. Close the old batch PR, keep its branch.
6. A second batch may be built on the first and tested at the same time; they land in order.

An approval stays good after a clean merge of master or of a batch, or a commit with only notes. Any other change is read again. A PR that raises the engine revision (`pypsa-gui/backend/services/adequacy/engine_revision.py`) takes the next free number when its batch is built (`MASTER-STATUS.md`).

## Tests on GitHub

| Check | Runs on | Must be |
|---|---|---|
| Guards (style, release note, licence lines, pictures) | every push | green |
| GUI backend, affected tests only | a PR's push; not with the label `lands-in-batch` | green, or skipped when it lands in a batch |
| GUI backend shard 1/8 to 8/8, QA drivers, page tests, browser journeys, Gridspine, Integration, macOS | branches `claude/batch-*` and master | all green on the exact version |
| Nightly journeys | master, by schedule | red since 30 December, see `MASTER-STATUS.md` |

Known trouble:

- A server part is cut at 120 minutes on a slow machine (they take 79 to 101). No test failed then: run the failed part again once. #3598 and #3603 in batch 87 make them shorter.
- `Integration` needs outside data hosts; a failure before any test ran may be run again once. A second failure is real.
- Tests that fail only in Claude's containers: list in `docs/agents/review-gk.md`, "Known container-only failures". They pass on GitHub.
- A small change can break a test that its own run doesn't select. Before asking for the batch run `tests/test_investment_case_tripwires.py` and `tests/test_template_names_in_engines.py`.
- Run again: `gh api -X POST repos/MLHaoChang/pypsa-eur/actions/runs/<run_id>/rerun-failed-jobs`.

## What only the owner decides

Moved results before they go live; gate files; the page design; costs and keys; new permissions; deleting others' work; who drives. Details: `OWNER-DECISIONS.md`.

## The same with one tool: independent agents

What makes a review worth something here: the reader **did not write the code, starts with an empty context, and reports before hearing the builder's view.** Keep that, whatever tool you use. Play the roles one after another, and say in the task note which one you play:

1. **Coordinator:** pick the first task or PR; write its brief from `session-brief.md`.
2. **Builder:** plan, build, test, push, open the PR.
3. **Reviewer, always in a fresh context** that did not write the code and gets only the PR number, the issue file and the review file, never the builder's reasons. One new context per role: GK, then second pass, then the others. Second pass doesn't see GK's text until its own is written. A reviewer of engine code calculates one case by hand or with another tool, and breaks the code once on purpose to see a test fail (`scripts/coord/mutants.py`). Each posts its own verdict comment. Never write a verdict for a check that was not done. If you can't open a fresh context, ask the owner to start one.
4. **Builder:** fix. **Reviewer:** read the change.
5. **Merge lead:** batch, full test, `premerge.sh`, merge.
6. **Coordinator:** notes, script, next.

Use a strong model for reviews and the calculation; a cheaper model is fine for tests, texts and searches. Do at most two or three PRs at once.

Claude's settings (`.claude/settings.json`, `.claude/hooks/`) block forbidden git commands by machine. Other tools have no such guard: keep the rules in `README.md` by hand.

## Commands

Run the scripts from a checkout of `master`, not of this branch.

| For | Command |
|---|---|
| Install | `pixi install --frozen -e default -e test` |
| Server tests | `pixi run gui-tests` (hours when run whole). One file: `pixi run -e test python -m pytest tests/<file> -q` in `pypsa-gui/backend`; several at once: add `-n 4 --dist loadfile` |
| Grid tests | `pixi run gridspine-tests` |
| Page tests | `npm ci`, then `npx vitest run <file>` in `pypsa-gui/frontend` |
| Tests touched by a change | `python3 scripts/coord/affected-tests.py` |
| Before each push | `scripts/coord/prepush.sh` |
| Before the last OK, if a figure can move | in `pypsa-gui/backend`: `python smoke/template_parity_fixture.py`, `python -m pytest tests/test_investment_case_tripwires.py`, `python tests/run_qa_drivers.py` |
| What a PR lacks | `python3 scripts/coord/gates.py <pr>` |
| May it land | `scripts/coord/premerge.sh <batch-pr>` |
| Start the app | `pixi run gui`, then http://localhost:5173 |

- `PREMERGE_REVIEWER_LOGINS` names the GitHub logins whose verdicts count; without it only the repository owner's login counts. If your tool posts comments under another login, set it to that login, after the owner agreed.
- `gates.py`, `premerge.sh` and `handover.py` need `gh`, signed in. They read; only you merge.
- Of `scripts/coord/`, these need Claude sessions: `sessions.py`, `spawn.py`, `whois.py`, `usage.py`, `cleanup.py`, `board.py`, `brief.py`, `handoff.py`, `events.py`. All others work with any tool.
- New failure data, prices and other values need a source that allows reuse. Values without that permission stay out of Git.
