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

Codex builds as many packages at a time as it can also review internally, up to about 20 (HYBRID-TEAM-3, 31 December 2026).

## The channel

One private issue: "GridSpine coordination | Codex and Claude" in the owner's private repository. One comment per event, in the form the issue's first text shows. Events: OFFER, ACK, STATUS, BLOCKED, HANDOFF, RELEASE, and WITHDRAW (only the coordinator).

- **Assignment id:** `CX-<number>-r<revision>`. A changed scope is a new OFFER with the next revision; an ACK counts only for the revision it names. The older revision is void from that moment.
- **Order:** the coordinator writes the reservation into the register first, then the OFFER, then Codex checks and sends ACK or BLOCKED. Nobody starts before the ACK.
- **Silence changes nothing.** A reservation ends only with RELEASE, WITHDRAW or the merge. After 24 hours without a word the coordinator asks; after that the owner decides.
- **Nobody listens all the time.** Claude's coordinator is woken every three hours (00:09, 03:09, 06:09 UTC and so on) and reads the channel first. While its machine runs, a watcher also looks every two minutes. Codex looks about every ten minutes while it works. So plan with an answer in minutes in the best case and in three hours at worst. Codex looks at start, before it builds, at milestones, before a PR, while it fixes findings, and at its end.
- Findings about code go on the PR. What may not be public goes only into the channel.
- `tools/channel.py --issue <repo>#<number> --for Codex` lists what is new and what is open. It only reads.

## Response process

`tools/channel.py` and `tools/resume.py` read these messages by their fields, so keep the names. Add `Session:` with a name of your own to every Codex message.

| Event | Who sends it | What the other side does |
|---|---|---|
| **OFFER** | coordinator, after the reservation is in the register | Codex: `check_assignment.py`, read the specification, then ACK or BLOCKED. Not started before that |
| **ACK** | Codex | Coordinator: register to "in development" with the session's name. The first valid ACK holds the assignment |
| **STATUS** | both | Nothing, unless it asks something in "Next action"; then answer with STATUS |
| **BLOCKED** | Codex | Coordinator: answer (STATUS), a new revision (OFFER) or WITHDRAW. Codex stops on that point and may go on with the other package |
| **HANDOFF** | Codex, when the PR is ready: full head sha, PR, evidence | Coordinator: check scope and evidence, call the reviewers, register to "in review". Findings are on the PR; Codex fixes them and sends HANDOFF with the new head |
| **RELEASE** | coordinator after the merge; Codex if it gives a package back | Register to "merged" or "free". Codex deletes nothing |
| **WITHDRAW** | coordinator only | Codex stops, pushes what it has to its branch, says so in STATUS |

The coordinator answers without the owner, unless it is about product, scope, cost or an open engineering question.

## When the owner gives work to Codex, and when Claude pauses

**The owner says it in a sentence to the coordinator** ("give the library charts to Codex"). The coordinator splits it into packages that share no file with other work, reserves them, writes the OFFERs, and tells the owner which parts can't be given away now and why. **The owner may also say it to Codex.** Then Codex posts STATUS with the wish and its proposal of files, and starts only after an OFFER, because only the register knows what is taken.

**The reserve.** The coordinator keeps at least two packages offered beyond the two in work, marked "Start: reserve". Codex may acknowledge and start the next reserve package, in the order of their numbers, as soon as it has a builder free. It doesn't need to ask. So Codex goes on when Claude pauses, for example because its tokens are used up.

**While Claude pauses, Codex still** builds the packages it holds and the reserve, answers findings, and hands over. **It doesn't** merge, give out tasks, or take anything that isn't offered. Finished PRs wait. When the reserve is empty too, Codex says so in the channel and stops; a takeover needs the owner's written word (`README.md`).

## Starting again without a memory

A new Codex session needs nothing but GitHub:

1. Check out `claude/merge-batches-list` in a worktree of its own (reading only).
2. `python3 .scratch/handover/tools/resume.py --for Codex` shows each open assignment: who holds it, branch and head, PR, verdicts on this head and on older ones, last message, next step.
3. Read the OFFER, the open findings on the PR and the note `STATE` below. Then say STATUS in the channel that you go on, with your session's name and the one you follow.

So that this works, before Codex stops: push everything to the package's branch and send a STATUS with **STATE**: done, next step, half-done files, open questions, how to test. Nothing that counts stays in a temporary folder or in a session.

## Several Codex sessions

- **One session receives the offers** (the Codex orchestrator) and sends every ACK. Builders and reviewers under it don't write ACKs.
- **The first ACK holds the assignment.** An ACK from another session is refused by the tool. To hand over inside Codex, the holder sends STATUS "handed to <session>", or the coordinator confirms it when the holder is gone.
- **The branch is the lock.** The first push creates `codex/cx-<number>-…` on GitHub. If the branch is already there and you are not the holder: stop and ask.
- **Files:** two packages given out at the same time never share a file; `check_assignment.py` refuses it.

## Evidence and working rules

`docs/agents/evidence.md`, the same for Claude's and Codex's builders. Until #3630 is on master, read it there: `git fetch origin claude/coordinator-v100-1797821935 && git show FETCH_HEAD:docs/agents/evidence.md`.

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
- Known failures on unchanged master are listed in `VALIDATION.md`, section 6; among them two in `tests/test_coord_brief.py` (not `test/test_coord_brief.py`, which passes). Name any other failure you see on master in the channel.

## How we grow

The limit of two is lifted (HYBRID-TEAM-3). After the first four Codex packages are merged, the coordinator gives the owner a review:

| Measure | From |
|---|---|
| Accepted packages a day; hours from ACK to all verdicts; hours in the reviewers' queue | times in the channel and on the PRs |
| Correction rounds | NOT OK verdicts per PR |
| Faults found after the merge | fix PRs and issues that name the package, in the first two weeks |
| Red tests | runs on the PR and in the batch, known failures left out |
| Conflicts between assignments | BLOCKED messages and merge conflicts |
| Tokens and machines | Claude: usage page. Codex: what its own tool shows, as far as it can |
| How often the owner was needed | owner decisions that name a package |

The same figures for four Claude packages of the same size and weeks stand beside them. The number of packages goes down again unless at least three of the four needed two correction rounds or fewer, no two pieces of work collided, and the reviewers' queue is shorter than a day. If the queue is the longest part, the next step is Codex as an extra reader (rule 9), not more builders.
