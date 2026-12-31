# Who does what, and how they work together

With Claude, about 20 to 30 sessions work side by side: one coordinator, three leads, reviewers, and a builder per piece of work. One tool alone can do the same by playing the roles one after another (last section).

The full rules are on master. This page only sums them up:

| File on master | Holds | Only for Claude Code |
|---|---|---|
| `.claude/skills/steward/SKILL.md` | How a builder brings a PR to master | session messages, `subscribe_pr_activity`, compaction, "archive" |
| `.claude/skills/coordinator/SKILL.md` | Sweeps, tasks, **Merging** | opening and archiving sessions, dashboards, wakes, usage |
| `docs/agents/session-brief.md` | First message to a builder | the id fields; the rest is a good task brief for any tool |
| `docs/agents/review-gk.md`, `review-gk-a.md`, `review-gk-b.md`, `review-ux.md` | What reviewers check | nothing, except session ids |
| `docs/agents/coordinator.md` | Ids of the sessions | all of it |
| `docs/agents/owner-decisions.md` | Every owner decision with its key, such as `BATCH-TEST-1` | nothing. Search it by key, don't read it whole; the newest rows may still wait in a PR (see `STATE.md`) |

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

First reviewers by area: **app** (server, assistant, projects, result pages); **A engine** (reliability, sizing, templates' calculation); **GridSpine** (grid studies, load flow, imports and exports); **finance**; **merge rules** (every gate file).

Which reviews a PR needs: `scripts/coord/gates.py <pr>` prints it. In short: code needs GK and second pass; a test file or a note needs GK only or nothing; Security, UX and Finance where they apply; gate files need GK merge rules and Security on the exact version, plus the owner's yes.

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

An approval stays good after a clean merge of master or of a batch, or a commit with only notes. Any other change is read again. A PR that raises the engine revision (`pypsa-gui/backend/services/adequacy/engine_revision.py`) takes the next free number when its batch is built (`STATE.md`).

## The same with one tool and no parallel sessions

Play the roles one after another, and say in the task note which one you play:

1. **Coordinator:** pick the first task or PR; write its brief from `session-brief.md`.
2. **Builder:** plan, build, test, push, open the PR.
3. **Reviewer, always in a fresh context** that did not write the code and gets only the PR number, the issue file and the review file, never the builder's reasons. One new context per role: GK, then second pass, then the others. Each posts its own verdict comment. Never write a verdict for a check that was not done. If you can't open a fresh context, ask the owner to start one.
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
