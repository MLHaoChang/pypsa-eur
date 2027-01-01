# A new developer team takes over a place

For people or any AI tool. The places keep their names (CODEX-A, CODEX-B, CODEX-C) whoever fills them, so nothing else has to be renamed. `CODEX-TEAM.md` holds the rules; they are the same for every team, whatever it is called there.

## What you need

- A GitHub account or app that may push branches to `MLHaoChang/pypsa-eur` and may write in the owner's private coordination repository. The owner gives both. You never need the right to merge.
- `gh`, signed in. Python 3.12 and Node 22 or newer.
- No key of a paid service, and nobody's password.

## Start

1. Clone the repository and set up the machine: `VALIDATION.md`, section 1, way B is enough for nearly all work.
2. A second worktree only for reading: `git worktree add --detach ../coordination origin/claude/merge-batches-list`. Bring it up to date before each package (`git fetch origin claude/merge-batches-list`, then `git checkout --detach FETCH_HEAD`).
3. Read `CODEX-TEAM.md` there, then `VALIDATION.md`. On master: `AGENTS.md` and `CODING_STANDARDS.md`. Everything else only when a package names it.
4. In that worktree, `python3 .scratch/handover/tools/resume.py --for CODEX-B` (your place) shows your packages and the next step of each.
5. Create your `STATE.md` and save every 15 minutes while you work (`CODEX-TEAM.md`, "Checkpoint").
6. Take the first package in your queue: check, ACK, build, draft pull request, HANDOFF. Its branch begins with `codex/`, as the offer says; the tools look for that.

An instruction missing here or wrong? Say it in one STATUS line with your proposal. The coordinator corrects this page.

## The swap (coordinator)

One place at a time; the other teams go on.

1. The owner names the new team and gives it access.
2. The old team takes no new package. It finishes what is in review, and pushes the rest with a STATE. What can't be finished: WITHDRAW, then an OFFER with the next revision that names the branch to go on from.
3. In `data/teams.json`, for that place: `who`, `lead` (the name the new team writes as `Session:`), place the old lead in `earlier_leads`, and set `lead_since` to the cutover UTC timestamp (format `YYYY-MM-DDTHH:MM:SSZ`). Set the cutover after the old lead has saved its work and stopped claiming packages. Historical messages stay readable. Assignment updates at or after the cutover require the current lead session. Run `tools/assignments.py` and push.
4. The first two or three packages are small ones from the queue. The usual reviews and the full test show the quality; there is no other entry test.
5. An offer that is waiting stays valid. The new lead runs full resume and may ACK it. An assignment already held by the old lead needs the next revision unless the old lead completes it before cutover.
6. The owner ends the old team's access once its last pull request is live.


## Adding a team place

The owner approves access for the new team. The coordinator adds a unique `CODEX-<ID>` row to `data/teams.json`. Use uppercase letters or digits in the ID, with hyphens between segments if needed. Use a unique session name, including across historical leads. Create the new team's private `state/<team-lowercase>` branch with STATE.md. Configure its own checkpoint schedule and cursor, and add it to any owner dashboards with explicit team lists. Run full resume for the new ID before the first offer. Record assignments under the new team ID and regenerate ASSIGNMENTS.md when assigning work. Existing team IDs, branches and PR verdicts stay in place.
