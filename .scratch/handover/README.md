# START HERE: taking over the work on GridSpine

This folder lets another tool (Codex, say) or a person go on with the work from this repository alone. The repository is public: nothing in here is secret.

## What GridSpine is

GridSpine (code in `pypsa-gui/`, grid studies in `gridspine/`) plans energy sites: data centres, microgrids, hydrogen and ammonia plants, mines, factories. The owner's main idea, for every template and in both modes (Guided and Expert):

1. The user sets a goal, for example hours a year without supply.
2. The tool shows the reliability the site has today, without upgrades.
3. It finds the cheapest investment that reaches the goal within limits such as CO2.
4. It checks the grid rules on exactly that design.
5. The user gets one checked result. Accuracy comes before speed: the whole chain may take up to 24 hours.

## Read in this order

1. `STATE.md`: who drives, what is live, what is open, which rules hold now.
2. `TASKS.md`: the task board, next up first.
3. `NEXT.md`: the coming steps, each with its first actions.
4. `ROLES.md`: who does what, how a task gets from issue to live, and how one tool alone does the same.
5. `PRS.md`: every open pull request (PR) and what it still needs.
6. `LOG.md`: what went live, by day.
7. On `master`: `AGENTS.md`, `CODING_STANDARDS.md`, `.claude/skills/steward/SKILL.md` (how a PR gets to master), `pypsa-gui/README.md`, `pypsa-gui/CONTEXT.md` (words of the app).

## Which branch holds what

| Branch | Holds |
|---|---|
| `master` | The product, the rules (`AGENTS.md`, `docs/agents/`, `.claude/skills/`), the owner's decisions (`docs/agents/owner-decisions.md`), most issue files (`.scratch/`) |
| `claude/merge-batches-list` | Plans and live state. **Its product code is old: read only `.scratch/` here.** This folder; `.scratch/integrated-tool-2026-12-31/` (plan and 92 tasks); `.scratch/one-template-2026-12-30/` (design rules, list of every function); `.scratch/merge-batches/LIST.md`; `.scratch/news/NEWS.md` |
| one branch per change | See `PRS.md`. A branch with unfinished work has a note `.scratch/handover/work/<branch-slug>.md` on it (rule since 31 December, so older branches may lack one; then read the PR text) |

Read a file without switching: `git show origin/claude/merge-batches-list:.scratch/handover/STATE.md`.

## One driver at a time

- The first line of `STATE.md` names the driver: `DRIVER: Claude` or `DRIVER: Codex, since <UTC>`. **Only the owner changes who drives.** If the line does not name you, you don't drive.
- Only the driver merges and gives out tasks.
- While Claude drives, Codex may do single tasks: `docs/agents/outsourced.md` on master lists them with a written brief each, on branches `outsource/<slug>`.
- An earlier owner decision, CODEX-OFF-1 (18 December 2026), took the two tasks then open with Codex back. HANDOVER-1 (31 December) does not give them out again. It says all context must be in Git so that another tool can continue; HANDOVER-2 adds: Codex takes over only when the owner says so.

## Take over in 10 steps

1. Get the owner's word that you drive now. If Claude sessions still run, ask the owner to stop them first.
2. `git fetch origin`, then read this folder in the order above.
3. Set up: `pixi install --frozen -e default -e test`. Check that `gh api repos/MLHaoChang/pypsa-eur --jq .full_name` works. See `ROLES.md`, "Commands".
4. Ask the owner for the held-back notes. **Some findings are held back from the public repository; ask the owner.** They live in a private place only the owner sees.
5. Work in a second checkout of this branch: `git worktree add --detach ../state origin/claude/merge-batches-list`. Change line 1 of `STATE.md` to `DRIVER: Codex, since <UTC>`, commit, `git push origin HEAD:claude/merge-batches-list`. This is the one `claude/` branch the driver writes to, because it is the shared notebook.
6. Run `python3 .scratch/handover/tools/handover.py` there. It reads GitHub anew and writes `TASKS.md`, `PRS.md` and part of `STATE.md`.
7. Finish the open batch first (`STATE.md`, "Batches open"): when its full test is green, run `scripts/coord/premerge.sh <batch-pr>` from a checkout of master; merge only if it says `ok to merge`.
8. Then finish open PRs in the landing order of `STATE.md` before you start a new task.
9. New tasks: first table of `TASKS.md`. Read the task's file, then `plan.md` ("Rules that prevent double work").
10. After each step: push the work, update its note, `data/*.json` and `LOG.md`, run the script again, push this branch.

## Rules that never bend

- Work on `codex/<task>` branches from `origin/master`. **Never push to a `claude/` branch.** To go on with one, start `codex/<task>` from its head, open a new PR, and close the old PR with a note that links the new one. Approvals don't move to the new PR; it is reviewed again.
- Two exceptions, both for the driver only: this branch, and **new** merge batches. A batch branch must be called `claude/batch-<number>`, because the full test and the merge check know only that name (`.github/workflows/test.yaml`, `scripts/coord/batch_check.py`).
- Never force-push, never rewrite history, never squash. Never skip, loosen or delete a test to get green.
- Never merge without the gates: reviews on the exact version, full test green, `premerge.sh` says ok.
- PRs that change the merge rules or build files (`scripts/coord/gate_files.py` has the list) also need the owner's yes to the exact version.
- Never put keys, e-mail addresses, client names or unpublished security faults into Git, PR texts or comments. `handover.py --check` looks for the first two only.
- Never spend money or use a key without the owner's word.

## Hand back

1. Push everything; every unfinished branch gets its note in `.scratch/handover/work/`.
2. No batch may be half landed: land it, or close its PR and keep its branch.
3. Run the script, write what happened on top of `LOG.md`, and list in `STATE.md` what is unclear.
4. When the owner says so, set line 1 of `STATE.md` to `DRIVER: Claude, since <UTC>` and push. Claude reads `LOG.md` and `PRS.md`, and does not push to `codex/` branches.
