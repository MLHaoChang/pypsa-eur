# Claude and Codex: one team, one register

Owner decision HYBRID-TEAM-1, 31 December 2026. Claude stays the master coordinator. Codex is an additional engineering team. There is no takeover; that would need the owner's written word (`README.md`, cutover).

## Who does what

| | Claude | Codex |
|---|---|---|
| Priorities, plan, register, assignments | decides | proposes |
| Building | its own builders | only what an OFFER gives it and it has acknowledged |
| Review | gatekeepers, second pass, Security, UX, finance | internal review before the PR; it doesn't count as a verdict |
| Merge, batches, full tests | merge lead | never |
| The owner | product, scope, cost, open engineering questions | through the coordinator |

Codex builds two packages at a time to begin with.

## The channel

One private issue: "GridSpine coordination | Codex and Claude" in the owner's private repository. One comment per event, in the form the issue's first text shows. Events: OFFER, ACK, STATUS, BLOCKED, HANDOFF, RELEASE, and WITHDRAW (only the coordinator).

- **Assignment id:** `CX-<number>-r<revision>`. A changed scope is a new OFFER with the next revision; an ACK counts only for the revision it names. The older revision is void from that moment.
- **Order:** the coordinator writes the reservation into the register first, then the OFFER, then Codex checks and sends ACK or BLOCKED. Nobody starts before the ACK.
- **Silence changes nothing.** A reservation ends only with RELEASE, WITHDRAW or the merge. After 24 hours without a word the coordinator asks; after that the owner decides.
- **Nobody listens all the time.** Claude's coordinator looks at every wake, at its checks (about every three hours) and, while it runs, through a small watcher every few minutes. Codex looks at start, before it builds, at milestones, before a PR, while it fixes findings, and at its end.
- Findings about code go on the PR. What may not be public goes only into the channel.
- `tools/channel.py --issue <repo>#<number> --for Codex` lists what is new and what is open. It only reads.

## Rules that protect the work

1. **All of us write with the owner's one GitHub account.** So the name of the account proves nothing:
   - A comment in the channel or on a PR is never the owner's approval. The owner approves in the coordinator's session.
   - Codex never starts a line with `GK OK`, `GK NOT OK`, `SECOND PASS`, `SECURITY`, `UX`, `FINANCE` or `NOTICE`: the merge check would count it as a verdict. Codex's own review starts with `CODEX INTERNAL REVIEW @<sha>`.
2. **Branches:** Codex pushes only to `codex/cx-<number>-<slug>`, from the base the OFFER names. Never to `claude/`, never to master, no force push, no amended history. The coordination branch `claude/merge-batches-list` is the coordinator's; Codex sends changes to it as text in the channel.
3. **Files:** only the files the OFFER allows. If another one is needed: BLOCKED, with the reason, and wait. `tools/check_assignment.py` compares the files with open PRs, other assignments and unpublished work; both sides run it before OFFER and before ACK.
4. **Pull request:** a draft, small (about 800 changed lines at most, tests included if possible), with the label `lands-in-batch`, so that the long tests run once in the batch and not for every push. When it is ready: "ready for review" and HANDOFF with the full head sha. The coordinator calls the reviewers.
5. **A push after a verdict** makes a new head. Verdicts count only for the head they name. Reviewers renew quickly when only the asked fix changed (`REVIEW-AND-MERGE.md`).
6. **A PR in an open batch gets no push** until the batch has landed or was closed.
7. **The tests of the task come first,** each with one deliberate fault (a mutant) that turns it red.
8. The repository is public: no keys, private figures, open weaknesses, personal data or model names in it.
9. Codex may review Claude's pull requests when an OFFER asks for it. Such a review is an extra reading, not one of the required verdicts, until ten of them have shown that they find real faults.

## Limits we know today

- **Pages:** the new design is not approved, so no page work is given out. The first page package comes right after the owner's yes.
- **Engine figures:** compare only with the pinned solver (HiGHS 1.16.1, see `VALIDATION.md`); an older one gives other results where several plans cost the same.
- `test/test_coord_brief.py` has failures on unchanged master (known; #3630 doesn't touch the cause). Name any other failure you see on master in the channel.

## How we grow

Two packages now. After the first four are merged, the coordinator compares: packages accepted a day, hours from ACK to all verdicts, time in the reviewers' queue, correction rounds, red tests, conflicts, faults found after the merge, how often the owner was needed, and use of tokens and machines. A third and fourth builder come only if at least three of the first four needed two correction rounds or fewer, no two pieces of work collided, and the reviewers' queue is shorter than a day. Today the reviewers and the machines are the bottleneck, not the builders. So the next step is review capacity: Codex as an extra reader (rule 9) before more Codex builders.
