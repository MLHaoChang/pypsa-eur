# START HERE: taking over the work on GridSpine

With this folder another tool (Codex, say) or a person can go on with the work from this repository alone. The repository is public: nothing secret is in here.

**You are a new developer team (people or another tool) taking the place of one Codex team?** Read `NEW-TEAM.md`; it is one page.

**You are Codex and work as part of the team?** Read `CODEX-TEAM.md`, then `TASK-REGISTER.md`, `VALIDATION.md` and `REVIEW-AND-MERGE.md`. The rest of this page is for a full takeover, which has not been decided.

**Nothing changes hands before the owner confirms it.** Until the owner has told you in writing that you drive (line 1 of `MASTER-STATUS.md` then names you), read as much as you like, but don't merge, don't give out tasks, don't stop or change anything.

## 1. What GridSpine is for

GridSpine plans energy sites: data centres, microgrids, hydrogen and ammonia plants, mines, factories. The same chain holds for every template and in both modes, Guided (step by step) and Expert (a workbench):

1. The user sets a goal, for example hours a year without supply.
2. The tool shows the reliability of the site as it is, without upgrades.
3. It finds the cheapest investment that reaches the goal within limits such as CO2.
4. It checks the grid rules on exactly that design.
5. The user gets one checked result. Accuracy comes before speed: the whole chain may take up to 24 hours.

## 2. How it is built

| Part | Where | What |
|---|---|---|
| Server | `pypsa-gui/backend/` (FastAPI, Python) | Projects, templates (`project_templates/`), calculation (`services/`: `solver/` least cost, `adequacy/` reliability, `integrated_design/`, `finance/`), web routes (`routers/`) |
| Assistant | `pypsa-gui/backend/harness/` | Chat, tools, prompts; its `README.md` is the contract |
| Pages | `pypsa-gui/frontend/src/` (React, TypeScript) | Guided, Expert, map, 3D, results |
| Grid studies | `gridspine/` | Load flow, short circuit, frequency, harmonics; files for PSS/E and PowerFactory |
| Calculation base | PyPSA, linopy, HiGHS | Installed packages |
| Library | `pypsa-gui/backend/services/library/` | Values with their sources: prices, technical values, failure data |
| European model | `Snakefile`, `scripts/`, `config/` | The original PyPSA-Eur; leave it alone |

Which file belongs to which feature: `IMPLEMENTATION-MAP.md`. Words of the app: `pypsa-gui/CONTEXT.md`.

## 3. Read in this order

| | File | Holds | Kept by |
|---|---|---|---|
| 1 | `MASTER-STATUS.md` | Who drives; what is live, in test, withdrawn; known faults; landing order | hand, part by script |
| 2 | `OWNER-DECISIONS.md` | What binds you, what is open, what nobody may do | hand |
| 3 | `REVIEW-AND-MERGE.md` | Roles, reviews, tests, batches, commands | hand |
| 4 | `TASK-REGISTER.md` (`.json` for machines) | Every task: state, what it waits for, branch, PR | register helper. If it is missing, use `TASKS.md` |
| 5 | `PRS.md` | Every open pull request (PR), what it lacks, next step; branches to keep | script |
| 6 | `NEXT.md` | The coming steps with their first actions | hand |
| 7 | `ACTIVE-SESSIONS.md` and `work/` | Who works on what now; a state note per session; work not published yet | sessions |
| 8 | `IMPLEMENTATION-MAP.md` | Feature to code to tests | hand |
| 9 | `VALIDATION.md` | How to prove that a change is right; known test results | hand |
| 10 | `LOG.md` | What went live, by day | hand |

Then on `master`: `AGENTS.md`, `CODING_STANDARDS.md`, `.claude/skills/steward/SKILL.md`, `docs/agents/session-brief.md`.

## 4. The plans that count

All on this branch unless a branch is named. If two disagree, the higher one in this list wins; the owner's rows win over all.

1. `docs/agents/owner-decisions.md` (master, and #3623)
2. `.scratch/integrated-tool-2026-12-31/plan.md`: the one plan, order and rules against double work; `issues/`: one file per task; `solve-years.md`, `scenarios-together.md`; `open-changes.md`: where each open PR goes
3. `.scratch/one-template-2026-12-30/`: `design-rules.md`, `spec.md`, `functions.tsv` (every function of the app), `feature-map.md`
4. `.scratch/map-3d-2026-12-30/spec.md`: map, site plan, 3D
5. `.scratch/integrated-design/` on branch `claude/reliability-network-spec`: goal, reliability, search, one result
6. `.scratch/library-review-2026-12-31/`: reviewed library values
7. `.scratch/engine-check-2026-12-22/` on master and on branch `claude/coordinator-v104-1797911074`: findings E1 to E9

## 5. Which branch does what

| Branch | Holds | Who writes |
|---|---|---|
| `master` | The product, the rules, the owner's decisions, older issue files | only the driver, only by batches |
| `claude/merge-batches-list` (this one) | Plans and live state. **Its product code is old: read only `.scratch/` here** | the driver and its helpers |
| `claude/batch-*` | Batches in test | the driver |
| other `claude/*` | One change each, see `PRS.md` | the Claude session that owns it |
| `codex/*`, `outsource/*` | Codex's work | Codex |

Read a file without switching: `git show origin/claude/merge-batches-list:.scratch/handover/MASTER-STATUS.md`.

## 6. Start Codex (reading and checking only)

1. `git clone https://github.com/MLHaoChang/pypsa-eur && cd pypsa-eur`, or `git fetch origin` in a clone.
2. `git worktree add --detach ../state origin/claude/merge-batches-list`, then read `../state/.scratch/handover/` in the order above.
3. `pixi install --frozen -e default -e test` in a checkout of master. Then `cd pypsa-gui/frontend && npm ci`.
4. `gh api repos/MLHaoChang/pypsa-eur --jq .full_name` must print the name.
5. Compare: `git ls-remote origin refs/heads/master` with `MASTER-STATUS.md`. If they differ, `python3 ../state/.scratch/handover/tools/handover.py` reads GitHub anew (about 5 minutes; `--no-gates` takes seconds).
6. Prove that tests run: `pixi run -e test python -m pytest tests/test_investment_case_tripwires.py -q` in `pypsa-gui/backend`.
7. Tell the owner what you found unclear or missing. Stop here until the owner confirms the switch.

While Claude drives, Codex works as an additional engineering team (owner decision HYBRID-TEAM-1): it builds only what an OFFER in the private channel gives it. The rules are in `CODEX-TEAM.md`; read that file first if you are Codex. The older way through `docs/agents/outsourced.md` and `outsource/<slug>` branches is closed.

## 7. The switch

| | Step | Who |
|---|---|---|
| 1 | Says in writing: Codex drives from now | **owner, and only the owner** |
| 2 | Publishes unfinished work, writes the last notes in `work/`, lands the open batch or closes its PR and keeps the branch, stops its sessions and timed jobs | Claude |
| 3 | Gives Codex access to the held-back notes. **Some findings are held back from the public repository; ask the owner** | owner |
| 4 | Runs `handover.py`, compares every open PR's version with `PRS.md`, and names what does not match | Codex |
| 5 | Sets line 1 of `MASTER-STATUS.md` to `DRIVER: Codex, since <UTC>` and pushes: `git push origin HEAD:claude/merge-batches-list` | Codex |
| 6 | First work: the open batch, then open PRs in landing order, then the first steps of `NEXT.md` | Codex |

Before step 1 is given, no session is stopped, no unfinished work is merged, no setting is changed.

There is one driver at a time. The driver alone merges and gives out tasks. An earlier decision, CODEX-OFF-1 (18 December 2026), took two tasks back from Codex; HANDOVER-1 to -3 (31 December) make a takeover possible and don't give those two out again.

## 8. Rules that never bend

- Codex works on `codex/<task>` branches from `origin/master` and **never pushes to an existing `claude/` branch.** To go on with one: start `codex/<task>` from its head, open a new PR, close the old one with a note that links the new one. The new PR is reviewed anew.
- Two exceptions, for the driver only: this branch, and **new** batches. A batch must be called `claude/batch-<number>`, because the full test and the merge check know only that name (`.github/workflows/test.yaml`, `scripts/coord/batch_check.py`).
- Never force-push, rewrite history or squash. Never skip, loosen or delete a test to get green.
- Never merge without the gates (`REVIEW-AND-MERGE.md`).
- No keys, e-mail addresses, client names, restricted figures or open security faults in Git, PR texts or comments. `handover.py --check` finds only keys and addresses.
- After each step: push the work, update its note, `MASTER-STATUS.md` and `LOG.md`.

## 9. Back to Claude

The same in reverse: the owner says so; Codex publishes everything, leaves no batch half landed, runs the script and writes what happened on top of `LOG.md`; line 1 becomes `DRIVER: Claude, since <UTC>`. Claude does not push to `codex/` branches.
