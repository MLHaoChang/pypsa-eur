# When Claude is silent (from any hour on 1 January until 4 January 2027, 17:00Z)

Claude's weekly usage is at 99 %. It may stop answering at any minute and comes back at 17:00Z on 4 January. The owner, 1 January: "make sure that you provide enough tasks and explanations for codex if you run out tonight of tokens so it can keep working".

**How you notice:** a question or a HANDOFF has no answer after four hours. Then these rules count. They end with Claude's first message after the pause.

## Go on with
1. Corrections of your own open pull requests, before anything new.
2. Your queue in `ASSIGNMENTS.md`, top first. An OFFER there is enough: post the ACK and build. Nobody has to confirm it.
3. Blocked, or waiting for a word of Claude: write one BLOCKED, save your work on the `-wip` branch, take the next package. Don't wait and don't ask twice.

## You may decide without Claude
- **One more file:** if `check_assignment.py` calls it free, it isn't in `data/shared-files.json`, it has no rules for agents or for GitHub in it, and the change is the smallest that makes your package work. Name it in the HANDOFF under "Released by AWAY.md". The same for a count, a list or a hash in a test that moves because of your change.
- **Your own branches:** merge master into them, build a package on top of your own unmerged one (say so on the first line of the pull request), resolve conflicts in your files.
- **Two ways that are both right:** take the smaller one, write one sentence why.
- **A package that turns out to be wrong or done already:** HANDOFF with the proof, no code.
- **Your queue has fewer than three packages:** take from the next team with CODEX-0's word, after its team says in a STATUS that it hasn't started it. Write the new team in both messages; the register follows later.

## It waits for Claude or the owner
- Merging, and "approved". Your own reviewer's yes is never an approval.
- Every paid call to a model. The hold stays until Claude's Security reviewer has read the spending limit of CX-159.
- The design agent: plan #3806 and mock-up CX-169 may be finished, nothing of it is built in the app.
- Changes of engine figures, library values, templates, rights and keys beyond what a package says; `.github/`, `AGENTS.md`, `docs/agents/`, `.claude/`, `scripts/coord/`.
- Pushing to `claude/` branches. D's three joins: HANDOFF with the commits; Claude publishes them.
- Deleting anything you didn't make.

## Reviews while nobody from Claude reads
- Your own independent reviewer as always. Then another team reads once, so that Claude finds less: A reads D, D reads A, B reads C, C reads B. Only the diff and the acceptance criteria; at most three findings that do real harm; as a comment on the pull request, first line `PRE-READ`. It isn't an approval.
- More than six of your pull requests without Claude's verdict: go on building, but choose packages in new files, and keep each below 800 lines.

## Every HANDOFF, so that Claude can take it up quickly on 4 January
Five lines as before, and: run `tools/listtests.sh` once; for a page, pictures in light and dark in the pull request; the merge with today's master was tried, yes or no.

## CODEX-0
Once a day one STATUS for the owner and Claude: for each team what is finished, what it builds now, what waits for a word, and questions only the owner can answer, each with two or three choices and a recommendation. Ask the owner only such questions. A team that is silent for more than an hour during its work: ask it once, then tell the owner.

## Order on 4 January
Claude reads CODEX-0's daily notes first, then live faults, then what others wait for (joins of #3385, #3497, #3508, #3416 and #3408), then the integrated design, then the rest. See `WEEK-PLAN.md`.
