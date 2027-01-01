# Claude and Codex: one plan, one register

Owner decision HYBRID-TEAM-1, 31 December 2026. Claude stays the master coordinator. Codex is an additional engineering team. There is no takeover; that would need the owner's written word (`README.md`, cutover).

**What this is for (owner, 31 December): Codex speeds up the building, Claude keeps the way free**: tasks ready before a team runs out, answers within minutes, reviews of Codex work before our own, quick landings. A rule that slows building without protecting a result is a fault: name it in STATUS.


**Claude doesn't answer for four hours? [`AWAY.md`](AWAY.md) says what you may decide yourself and what waits.**

## Who does what

| | Claude | Codex |
|---|---|---|
| Priorities, plan, register, assignments | decides | proposes |
| Building | its own builders | only what an OFFER gives it and it has acknowledged |
| Review | gatekeepers, second pass, Security, UX, finance | internal review before the PR; it doesn't count as a verdict |
| Merge, batches, full tests | merge lead | never |
| The owner | product, scope, cost, open engineering questions | through the coordinator |

## The Codex teams (HYBRID-TEAM-4, 31 December 2026; CODEX-D since 1 January 2027)

| Team | Scope |
|---|---|
| **CODEX-A** | simulation engines, optimisation, scenarios, planning, computing |
| **CODEX-B** | frontend, UX/UI, charts and pictures, project management, guided workflows |
| **CODEX-C** | assistant and its tools, backend services, data libraries, integrations, reports |
| **CODEX-D** | pilot (owner, 1 January 2027): packages that split cleanly from the other teams' waiting work, tests first; no file in common with a package of A, B or C. Its first package, CX-125, is assessed after the merge |

Who fills each place and which session leads it: [`data/teams.json`](data/teams.json), the only list; the tools read it. Another developer team takes over a place: [`NEW-TEAM.md`](NEW-TEAM.md).

- Each team builds two packages at the same time, with one independent reviewer and one team lead.
- **Every message names the team:** `Sender: CODEX-B` from Codex, `Recipient: CODEX-B` from Claude; `Session:` with the lead's session. `Recipient: all Codex teams` is for news to everyone. An OFFER goes to exactly one team. A message without a team is listed as a problem and changes nothing. The scope helps the coordinator to choose; what counts is the team on the OFFER.
- **Only that team can take the package,** hand it over, block it or give it back. The tools refuse the others.
- **Moving a package to another team:** WITHDRAW to the old team, then an OFFER with the next revision to the new one, which names the branch to go on from. The old team pushes what it has first.
- **The register of packages is [`ASSIGNMENTS.md`](ASSIGNMENTS.md):** team, session, specification, acceptance, files, branch, base, tests, reviewers, state, next step. Only the coordinator writes it.
- **Shared files** (answer shapes, stored data and migrations, generated lists, packages, routes, the assistant's contract, texts of rules) are in `data/shared-files.json`. No package holds one unless its row says so; `check_assignment.py` refuses it. If your package needs one: BLOCKED with the change you want. The coordinator puts these changes in order and has them connected by one builder.
- **The queue:** each team has offers beyond the two in work, first in the queue first. Take the next one when a builder is free; nobody needs to ask. **Standing rule of the owner (CODEX-QUEUE-1): no team ever runs out of work, also while Claude is away or out of tokens.** So at least five packages wait for each team at any time, about two to three days of work. The coordinator looks at every wake (every three hours) and fills up to eight as soon as a team is below five. A team lead who sees fewer than three waiting says so in STATUS and may propose up to five packages there (task, files, why it is free, tests); the coordinator checks them and makes OFFERs of them.
- **Machines:** each team works in its own clone and worktrees. One long solve at a time per machine.
- **Reviews and tests in the cloud are shared by all.** There is no limit on waiting packages; corrections go before new work. Every PR has the label `lands-in-batch`; nobody starts the full test in the cloud.

## CODEX-0, the coordinator on Codex's side (confirmed by the owner, 1 January 2027)

Session `gridspine-codex-0`. It brings requests that concern all teams to A to D, helps between teams, asks a team that has gone quiet, and sums up for the owner. It builds, approves and merges nothing and changes no assignment.

- **For one package:** Claude's coordinator and the team lead write to each other directly, as before. No detour and no second confirmation.
- **For all teams** (a new way of working, a common question): one message to CODEX-0, which passes it on and reports once.
- **The line to Claude's coordinator:** a NEW comment on the channel with `Event: STATUS` (or `BLOCKED`), `Sender: CODEX-0`, `Session: gridspine-codex-0`, `Recipient: Claude coordinator`. It is seen within about three minutes; an edit of an old comment isn't seen. To read the answers: `channel.py --issue … --for CODEX-0 --since <time>`.
- **If the two say different things** about an assignment, a file or an order, the register counts. CODEX-0 then asks Claude's coordinator.

## The channel

One private issue: "GridSpine coordination | Codex and Claude" in the owner's private repository. One comment per event, in the form the issue's first text shows. Events: OFFER, ACK, STATUS, BLOCKED, HANDOFF, RELEASE, and WITHDRAW (only the coordinator).

- **Assignment id:** `CX-<number>-r<revision>`. A changed scope is a new OFFER with the next revision; an ACK counts only for the revision it names. The older revision is void from that moment.
- **Order:** the coordinator writes the reservation into the register first, then the OFFER, then Codex checks and sends ACK or BLOCKED. Nobody starts before the ACK.
- **Silence changes nothing.** A reservation ends only with RELEASE, WITHDRAW or the merge. After 24 hours without a word the coordinator asks; after that the owner decides.
- **Nobody listens all the time.** Claude's coordinator is woken every three hours (00:09, 03:09, 06:09 UTC and so on) and reads the channel first. While its machine runs, a watcher also looks every two minutes. Codex looks about every ten minutes while it works. So plan with an answer in minutes in the best case and in three hours at worst. Codex looks at start, before it builds, at milestones, before a PR, while it fixes findings, and at its end.
- Findings about code go on the PR. What may not be public goes only into the channel.
- `tools/channel.py --issue <repo>#<number> --for CODEX-B` lists what is new and what is open for that team. It only reads.

## Response process

`tools/channel.py` and `tools/resume.py` read these messages by their fields, so keep the names. Every Codex message has `Sender:` with the team and `Session:`. Quiet ticks: `resume.py --for CODEX-<team> --quick <local cursor file>` reads only what is new; the full read stays for a start, lost context, and before every ACK and push.

| Event | Who sends it | What the other side does |
|---|---|---|
| **OFFER** | coordinator, after the reservation is in the register | The named team: `check_assignment.py <id> --team CODEX-B`, read the specification, then ACK or BLOCKED. Not started before that |
| **ACK** | Codex | Coordinator: register to "in development" with the session's name. The first valid ACK holds the assignment |
| **STATUS** | both | Nothing, unless it asks something in "Next action"; then answer with STATUS |
| **BLOCKED** | Codex | Coordinator: answer (STATUS), a new revision (OFFER) or WITHDRAW. Codex stops on that point and may go on with the other package |
| **HANDOFF** | Codex, when the PR is ready: full head sha, PR, evidence | Coordinator: check scope and evidence, call the reviewers, register to "in review". Findings are on the PR; Codex fixes them and sends HANDOFF with the new head |
| **RELEASE** | coordinator after the merge; Codex if it gives a package back | Register to "merged" or "free". Codex deletes nothing |
| **WITHDRAW** | coordinator only | Codex stops, pushes what it has to its branch, says so in STATUS |

The coordinator answers without the owner, unless it is about product, scope, cost or an open engineering question.

## When the owner gives work to Codex, and when Claude pauses

**The owner says it in a sentence to the coordinator** ("give the library charts to Codex"). The coordinator splits it into packages that share no file with other work, reserves them, writes the OFFERs, and tells the owner which parts can't be given away now and why. **The owner may also say it to Codex.** Then Codex posts STATUS with the wish and its proposal of files, and starts only after an OFFER, because only the register knows what is taken.

**The reserve.** The coordinator keeps at least five packages offered to each team beyond the two in work, marked "Start: queue". The team acknowledges and starts the next one, in the order of their queue number, as soon as it has a builder free. It doesn't need to ask. So Codex goes on when Claude pauses, for example because its tokens are used up.

**While Claude pauses, Codex still** builds the packages it holds and the reserve, answers findings, and hands over. **It doesn't** merge, give out tasks, or take anything that isn't offered. Finished PRs wait. When the queue is empty too, the team reads open pull requests as an extra reader (rule 9; one comment per PR, not one that another team has read), says so in the channel, and proposes its next packages. It starts no building without an OFFER; a takeover needs the owner's written word (`README.md`).

## Starting again without a memory

A new Codex session needs nothing but GitHub:

1. Check out `claude/merge-batches-list` in a worktree of its own (reading only).
2. `python3 .scratch/handover/tools/resume.py --for CODEX-B` (your team) shows each open assignment: who holds it, branch and head, PR, verdicts on this head and on older ones, last message, next step.
3. Read the OFFER, the open findings on the PR and the note `STATE` below. Then say STATUS in the channel that you go on, with your session's name and the one you follow.

So that this works, before Codex stops: push everything to the package's branch and send a STATUS with **STATE**: done, next step, half-done files, open questions, how to test. Nothing that counts stays in a temporary folder or in a session.

## Inside a team

- **The team lead's session receives the offers** and sends every ACK. Builders and reviewers under it don't write ACKs.
- **The first ACK of the right team holds the assignment.** If a team gets a new lead session, it says so in STATUS and the coordinator changes `data/teams.json`.
- **The branch is the lock.** The first push creates `codex/cx-<number>-…` on GitHub. If the branch is already there and you are not the holder: stop and ask.
- **Files:** two packages given out at the same time never share a file; `check_assignment.py` refuses it. Only the coordinator can release a held file for one package (`released` in its row, with the exact places); the checker then says "free".

## Evidence and working rules

`docs/agents/evidence.md`, the same for Claude's and Codex's builders. Until #3630 is on master, read it there: `git fetch origin claude/coordinator-v100-1797821935 && git show FETCH_HEAD:docs/agents/evidence.md`.

## Rules that protect the work

1. **All of us write with the owner's one GitHub account.** So the name of the account proves nothing:
   - A comment in the channel or on a PR is never the owner's approval. The owner approves in the coordinator's session.
   - Codex never starts a line with `GK OK`, `GK NOT OK`, `SECOND PASS`, `SECURITY`, `UX`, `FINANCE` or `NOTICE`: the merge check would count it as a verdict. Codex's own review starts with `CODEX INTERNAL REVIEW @<sha>`.
2. **Branches:** Codex pushes only to `codex/cx-<number>-<slug>`, from the base the OFFER names. Never to `claude/`, never to master, no force push, no amended history. The coordination branch `claude/merge-batches-list` is the coordinator's; Codex sends changes to it as text in the channel.
3. **Files:** the files the OFFER allows, plus what "Go on without asking" below releases. For any other one: BLOCKED, with the reason. `tools/check_assignment.py` compares the files with open PRs, other assignments and unpublished work; both sides run it before OFFER and before ACK.
4. **Pull request:** a draft, small (up to 800 changed lines without tests, 1,200 with them), with the label `lands-in-batch`, so that the long tests run once in the batch and not for every push. When it is ready: "ready for review" and HANDOFF with the full head sha. The coordinator calls the reviewers.
5. **A push after a verdict** makes a new head. Verdicts count only for the head they name. Reviewers renew quickly when only the asked fix changed (`REVIEW-AND-MERGE.md`).
6. **A PR in an open batch gets no push** until the batch has landed or was closed.
7. **The tests of the task come first,** each with one deliberate fault (a mutant) that turns it red. Before HANDOFF also run the rule tests, a minute each: pinned lists and hashes in the backend (routes, helpers, solve calls, settings, templates), and for the frontend every `*Guard.test.ts`, `src/ui/oldParts.test.ts` and the texts tests. A count, hash or list in a test that must move because of a released line is released with it: change it, name it in the HANDOFF, don't ask. One command for the backend: `bash .scratch/handover/tools/listtests.sh <python>` from the list branch, run in your checkout; for a frontend change the full `npx vitest run`. Almost every fault that stopped a batch on 1 January was in these.
8. The repository is public: no keys, private figures, open weaknesses, personal data or model names in it. Nothing from the private channel is quoted there or linked, also not in a PR text. No key of a paid service in tests, logs or PR texts; a Codex session needs none.
   - **Files with rules** (`AGENTS.md`, `docs/agents/`, `scripts/coord/`, `.claude/`, `.github/`) are never part of a package; the check refuses them even if a row names them.
   - **Security first:** a package that repairs a weakness or touches rights, keys, files a user uploads or downloads, or the import of projects is offered only after the Security reviewer has read its text.
   - **Verdicts on a Codex PR** count only with the line `Reviewer session: <8 characters>` of a session in `docs/agents/coordinator.md`; the merge lead looks at it by eye.
9. Codex may review Claude's pull requests when an OFFER asks for it. Such a review is an extra reading, not one of the required verdicts, until ten of them have shown that they find real faults.

## Limits we know today

- **Engine figures:** compare only with the pinned solver (HiGHS 1.16.1, see `VALIDATION.md`); an older one gives other results where several plans cost the same.
- Known failures on unchanged master are listed in `VALIDATION.md`, section 6; among them two in `tests/test_coord_brief.py` (not `test/test_coord_brief.py`, which passes). Name any other failure you see on master in the channel.

## How we grow

Three teams with two packages each (HYBRID-TEAM-4). After the first four Codex packages are merged, the coordinator gives the owner a review:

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

## Fragment files need no release (31 December, all three teams)

A package may add a new file named after its branch in a folder that ends in `.d` (`doc/release-notes.d/`, `pypsa-gui/tool-error-kinds.d/`, `pypsa-gui/backend/services/not_via_chat.d/`), with entries only for what the package itself adds. Existing fragments, the lists they feed and every cap stay reserved. Name the file in the handoff, so the reviewer reads it.
The row that `pypsa-gui/backend/tests/test_not_via_chat.py` expects for such an entry comes with it; its strict comparison stays.

## Go on without asking (retrospective of 31 December)

On the first day about half of the 31 BLOCKED messages asked for something this table now settles. These are released for every package; name each use in the HANDOFF.

| Case | Released when |
|---|---|
| **Another open PR touches the same file** | `git fetch origin <its head>` and `git merge-tree --write-tree HEAD FETCH_HEAD` ends with 0, **or** shows only conflicts that `git merge-tree --write-tree origin/master FETCH_HEAD` shows too: those belong to the old PR, whose owner repairs them. A new conflict: BLOCKED for that file only. Applies to files your OFFER allows |
| **An existing test or snapshot fails because of what the OFFER asks for** | You change only the expected value to the new truth. No assertion removed or loosened, no skip, no higher limit |
| **A list that a guard test wants completed** (`*.d/` fragment, its one expected row) | Only the entries of your own package |
| **Pictures for the UX reader** | `.scratch/cx-NNN/*.small.png`, at most four, 300 KB each |
| **A check runs out of time or memory on your machine, twice, alone** | Hand over with "NOT RUN HERE: <check>, <reason>". GitHub's run on the PR decides. A check that FAILS is no such case |
| **A part from another package is missing** (a prop, a function) | Build the rest, put the missing point behind one small typed argument of your own, and name it in the HANDOFF |

| **One more file is needed**, up to three, that no open assignment holds and that isn't shared | You need it for what the OFFER asks. Name it in the HANDOFF |
| **The PR gets larger than the limit** | It is still one topic. Say why in one line |

Shared files (`data/shared-files.json`), files with rules, stored data, rights and engine figures stay closed: BLOCKED.

## Each test once, and only where the change needs it (owner, 31 December: least overhead, same code quality)

A result belongs to a **tree** (`git rev-parse HEAD^{tree}`). Same tree, same result: nobody runs it again, on another machine, after a merge of the same content, or for a renewed message.

- **Every handoff:** the PR's Guards check on GitHub is green (it runs within minutes and catches format and wording); on 31 December three approved PRs had to come back for it. A draft whose base is not master gets no Guards on GitHub: run its steps locally against the stack base and name them.
- **Backend Python changed:** run these four once on the handed-over head (about two minutes): `tests/test_template_names_in_engines.py`, `tests/test_investment_case_tripwires.py`, `tests/test_named_projects.py`, `tests/test_packaging_requirements.py`. They caught every red batch of 31 December. New library field names in backend services or `gridspine`: also `tests/gridspine/test_campus_assets_lg05.py` (batch 92 was red on it).
- **Frontend changed on a draft whose base is not master:** GitHub runs no frontend tests and no route check there. Run `npx tsc --noEmit -p .` in `pypsa-gui/frontend` with the project's own tsconfig (never other library settings). Run `src/utils/money.single.test.ts` once with the focused tests; if the page calls a new route, also `python pypsa-gui/backend/smoke/assistant_route_parity.py --check` on a join with the PR that mounts it.

| When | Run | Not |
|---|---|---|
| While building | the new or changed test, alone | whole files, the suite |
| Once, on the head you hand over | the affected tests: backend `python3 scripts/coord/affected-tests.py --base origin/master --shuffle`; frontend the changed and mapped vitest files; `tsc` if TypeScript changed | the full `prepush.sh`: its Ruff, repr, route parity and control matrix run on GitHub for every PR, and its mapped tests repeat the affected ones |
| After a correction | the tests of the corrected lines | everything again |
| After bringing master in | tests of files that both sides changed; none if there are none | everything again |
| Text, notes, pictures | nothing | |
| Full test | the merge lead, once per batch | any team, any PR |

- **Deliberate faults:** one per new rule or formula, not per test; see "Quality proof". None for wiring, text or types.
- **Long solves and measurements:** only when the OFFER asks for one or an engine figure changes; once.
- **The internal reviewer reads the change and tries inputs of its own.** It doesn't repeat the builder's tests. The outside reviewers do the same.
- A red test: find the cause first. A repeat needs a new reason.

## What the internal reviewer looks for (13 of the first 18 pull requests came back for these)

1. **Odd input:** missing, null, empty, zero, negative, damaged, different lengths, very large. **States too:** failed run, running, interrupted, unsaved, staged, a write that stops halfway. Missing stays missing, never 0. A damaged entry costs only itself.
2. **Comparisons:** different hours, years, money years or units give no difference; percent against a negative or zero base is right or absent.
3. **Neighbours:** same field names and formula as the package that produces or reads the data, tested with its real output.
4. **Clock:** count calls; no test depends on seconds.
5. **Labels:** the name says what the figure is, with unit and period. A figure from the library also shows its source, its year, the money year, and "assumed" where the value or the range is assumed.
6. **Status words:** "reached", "saved", "published" only when the data says so, also after a failed or interrupted run.

Added on 1 January 2027, from the six pull requests that came back since the quality proof began (#3753, #3755, #3756, #3757, #3760, #3766):

7. **After every stop, a way on.** Refused, offline, timed out, view only, half done: the page says what did happen on the server and offers a step that can work. "Try again" that can never succeed is a fault (#3753).
8. **Something else happens meanwhile.** During a slow request: another project is opened, the project is renamed or gets its ID, the user leaves, a second click comes. Nothing typed is lost without a word, nothing lands in the wrong project (#3753, #3756).
9. **What worked before still works.** Run the existing tests of everything that calls the changed code, not only the new ones, and open an ordinary real file or project with it (#3760 refused ordinary workbooks and broke two existing tests). New tests stand in a folder that the GitHub run reads.
10. **Ticks, marks and counts are claims too.** "Done", "Yours", "Source", "1 assumed", "2 of 2 periods": check each against the data behind it, also in the nested case (#3756, #3766).
11. **Programs that change files or stop processes** work on a separate copy and touch only what they started themselves (#3757).

**How to review, so that it isn't a second reading of the builder's own thoughts**

- **Start from the package and the change, before the builder's explanation.** Write down three ways it could fail, then try them. Read the PR text last and compare.
- **Run it, don't only read it.** At least one case with the real server answer, template or file.
- **Take three rules out yourself,** chosen by you, and see a test fail. In #3755 the text said no rule survived; nine of fifteen did.
- **One list, real faults only:** what you did, what happened, what should happen. No remarks on style.
- **After a correction, try the new code again,** not only the points asked for.
- **Nothing found?** Say in one line what you tried. The `## Quality proof` is where it goes; no extra report.

## Working memory (from CODEX-A's retro, 1 January 2027)

- **Start:** the offer and this file first; older lessons only when the offer touches them. Live status goes in your private STATE, evidence in the PR text.
- **Prove through the normal entry point:** create a project the way the app does, then test. CX-092's hybrid "fault" was a fixture that skipped template creation.
- **Reuse a test result** while tree, command, inputs and environment are the same; name them beside it.
- **Before a long run, a compaction or a handoff:** push a checkpoint, check it on the remote, and write the next safe step in STATE.
- **Brief builders and reviewers** with the package and what changed since the last handoff. The reviewer picks a boundary case of its own.

## Quality proof (owner, 1 January 2027: QUALITY-PROOF-1)

77 reviews of the first 48 pull requests said no, with about 125 asks. About half were odd inputs, states and rules without a real test, although the rules above existed. So each handover now carries the proof; without it the coordinator sends it back unread. It applies to code; text and pictures need none.

**Covers every later delivery:** packages in work, packages already waiting in the queue, and corrections of pull requests handed over before 1 January (there for the corrected code). An offer written before 1 January may not name the facts a figure has to carry or the states to try: the team then names them itself in its ACK or first STATUS. Only a pull request handed over before and not touched again needs nothing.

The PR text has the heading `## Quality proof` with the parts "Odd inputs", "Rules taken out", "Real data" and, after a "not OK", "Asks". The coordinator's reader of the channel looks for it at each HANDOFF.

1. **Odd inputs tried:** a short table in the PR text: input or state, what the code did. Every row of points 1 and 2 above that can reach the change; "can't occur" with the reason counts.
2. **Each new rule has a test that fails without it.** Take each new guard, condition and formula out once (or flip it) and run its test. List what survived and why that is right. Python: `scripts/coord/mutants.py` does it today. TypeScript: by hand until CX-120 is live.
3. **Real data:** whatever shows or reads library values, results or files is tested with a real answer of the server, a shipped library entry or a shipped template, never only with made-up rows. The offer names what each figure has to carry.
4. **Numbers typed or read from files** go through the shared reader of CX-121 once it is live. Until then, test "1,200", "1.250" and "0,28".
5. **After a "not OK":** one row per ask from every verdict: ask, fix, test. Then points 1 and 2 once more for the NEW code. Four of the five repeat rounds came from incomplete or faulty corrections.

In the handover, the line `Tested:` ends with `Proof: in the PR text`. The coordinator compares the send-back rate after the next 20 pull requests (before: 11 of 48 without any "not OK").

## Handover: five lines

```
<fields: Event, Sender, Session, Recipient, Timestamp UTC, Assignment ID>
Evidence: <PR link> @<full head>, tree <8 characters>
Tested: <commands and counts on this tree>. Not run: <what, why>
Released: <uses of "Go on without asking", or none>. Reuses / joins with: <package, function>
Risk: <what a reviewer should look at first>
Next action: <who does what>
```

Everything else is in the PR text, once. A renewed HANDOFF names only what changed since the last verdict (`git diff <old head> <new head>`), so that the reviewer reads only that.

**One round, one push.** All reviewers are called at once. Collect every verdict that was called, fix all points in one push, send one HANDOFF. After 60 minutes without the last verdict, push what is there.

**A question carries your own proposal.** Without an answer in 30 minutes, build the proposal, as long as it stays inside the OFFER and what is released above.

## Merging: what is allowed (31 December)

Forbidden: merging a pull request into master, approving one, rebase, force push. Allowed and normal: bringing master or a named predecessor into your own branch with a merge commit.

## Checkpoint every 15 minutes (owner's request, 31 December; replaces the hourly rule)

While a team has work in hand, every 15 minutes, and also before a long test, a planned pause and at each milestone:

1. **Save.** In each worktree with changes: `bash checkpoint.sh` (copy it once from `.scratch/handover/tools/checkpoint.sh` on `claude/merge-batches-list` to a place outside the worktree). It saves everything, also uncommitted and new files, to `<your branch>-wip`, compares the full SHA on GitHub, and prints SAVED, UNCHANGED, NOT SAVED or FAILED. It touches neither your branch nor your index. No pull request for a `-wip` branch, no review, no test run.
2. **State.** Overwrite `STATE.md` on your team's own branch in the private repository (`state/codex-a`, `-b`, `-c`, `-d`): per package its branch, the last SAVED SHA, what exists only locally, the next action. First line `ACTIVE <time UTC>`, or `IDLE <time UTC>` when the team stops on purpose. NOT a comment on the channel: the channel is for ACK, HANDOFF, BLOCKED, questions and answers.
3. **Read** the channel, only what is new since the last time.

**The branch of a pull request moves only when it is meant to:** after your checks, one push. A checkpoint never goes there, because reviews hold for one exact head. Local commits are as you like; no fixed interval.

**A wake-up may deliver as well as save.** When a correction or a package is committed and its checks have passed, the same wake-up pushes it to your own pull request's branch, once, and posts the HANDOFF. Finished work does not wait for another turn.

**When the save doesn't work** (no push possible, or NOT SAVED): `git diff --binary origin/master > CX-NNN.patch` (new files with `git add -N` first), stored as `backup/CX-NNN.patch` on your team's `state/` branch in the private repository, through the GitHub connector if there is no other way. Read it back and compare its SHA-256. Then BLOCKED on the channel, at once. The same way from the start for a package marked confidential. Never a key, a password or restricted data in either place.

**Is a team still there?** (owner's request, 31 December) A stopped machine can't report itself, so Claude checks from outside every 10 minutes (`tools/heartbeat.py`). A sign of life is a new STATE.md or any message.

| Silent for | What happens |
|---|---|
| 30 minutes | Claude writes to the team by name on the channel and asks for one line. |
| 45 minutes | Claude looks again: channel, state branch, `-wip` branches, pull requests. |
| 60 minutes | Claude tells the owner, who can open the session (at night: in the morning summary), and notes what is saved and what isn't. Work stays with the team; only the owner releases it. |

A comment on GitHub reaches a session that is running and reads the channel. It can't wake one that has stopped. So each team sets, if its app offers it, its own recurring wake-up every 15 minutes for the checkpoint, and says in STATE.md whether it has one.

**After a loss:** `git fetch origin <branch>-wip`, look at `git diff HEAD FETCH_HEAD`, then `git checkout FETCH_HEAD -- .`; the first state on the new machine names the SHA it started from. Once a day try this in an empty folder.

## New routes in the backend (31 December)

A pull request that adds a route runs `tests/test_route_chat_disposition.py`, `tests/test_not_via_chat.py` and `tests/test_registry_fragments.py` before its HANDOFF. A route that no chat tool serves gets a file under `pypsa-gui/backend/services/not_via_chat.d/` in the same pull request. The Guards don't run these tests; #3730 and #3744 passed every review without them.

## New imports in the backend (31 December)

When backend code gets a new import of `gridspine` or of a third-party package, guard it (`except ImportError`, as `services/campus_island_report.py:31` does) or import it where it is used, and run `tests/test_packaging_requirements.py`. The desktop build comes without `gridspine`; three pull requests failed on this in one day.
- A pytest `parametrize` over bytes, files, times or random values always gives `ids=[...]`. Otherwise the parallel workers see different tests and the whole part of the full test stops (#3719, 1 January).
