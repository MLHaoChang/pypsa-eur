# Several server processes on the same projects

Status: draft for the owner. Design only; nothing is built (ONE-PROCESS-1, step 2). Measured 22 December 2026 on #3058, which contains #3055. Details and sources: [design-appendix.md](design-appendix.md).

| Option | What users gain | What can go wrong with their work | New infrastructure | Desktop app | Pull requests | Running cost |
| --- | --- | --- | --- | --- | --- | --- |
| **A. One server, solves in a separate worker process (recommended)** | Light pages stay fast while someone solves (during studies and grid runs only after step 6). Several solves can run at once (after step 7). A crashed solve no longer takes the app down. | A result could come back to a project that changed meanwhile. The hand-back checks for that and refuses it. | None | Same code. About 0.5 GB more memory during a solve. | 7, plus 4 already filed | The same machine, if it has a spare core and 0.5-1.6 GB of memory per solve |
| **B. A separate server for each team, each with its own projects** | Teams never slow each other down | Nothing new if each server has its own web address and its own secrets. Teams can't share projects or accounts. | One more server and project store per team | None | 0; possible today | About 0.5 GB of memory per team plus its projects; one more server to look after |
| **C. Several servers on one store, each project owned by one of them** | Room for many more people. A restart affects only part of them. | A server that stalled and comes back could save over newer work, so every save must first prove it still owns the project | Postgres, and a router that sends each user to the right server | None, but two ways of running to keep tested | 10 to 15, and best after A | A larger machine or a second one, plus Postgres |
| **D. Several servers, with open projects kept in Postgres or Redis** | Any server can answer anyone | Two people's edits can overwrite each other unless every edit path is rewritten | Postgres and Redis | None, but two ways of running to keep tested | 15 or more | As C, plus Redis memory for every open project and its undo history |

The PR counts are estimates from the list of what lives in memory. For scale: a server with 4 processors and 16 GB costs [about $121 a month at AWS](https://calculator.holori.com/aws/ec2/t3.xlarge/us-east-1), before storage and traffic.

## Recommendation

**Choose A, and don't build C or D now.** Solves are what slows one server down most, and A fixes that without a second server on the store. If the cheap fixes and A are not enough, use B where teams don't share projects, and C where they do. C becomes worth it when A is in place and one server still has about 60 projects open at once (about 150 after the merged status request, POLL-1).

**When to build it.** Do the four filed fixes and step 1 now; they help every user. Start step 2 when a shared server shows one of these in a normal week:

- 10 or more projects open at the same time, or
- on three days, a solve waited more than two minutes for someone else's.

Solve waits are in the stored job list. Open projects can be counted from the live edit locks, but only at that moment, so someone has to look at busy hours, and people who only read are not counted. The thresholds are my judgement; look at them again after the filed fixes.

## What one process can and can't carry

A "light request" is the small status call that every open project sends about 54 times a minute.

| Load | One process today | Solve in its own process |
| --- | --- | --- |
| Light requests, nobody solving | 79 a second | 79 a second |
| Light requests while someone solves | **14 a second** | **74-77 a second** |
| Slowest 5% of them, 20 clients | **7.6 s** | **0.34 s** |
| Two solves at once | no gain: 51 s, against 49 s one after the other | full gain: two 36 s solves done in 36 s |

- **Users.** 14 a second is about 16 open projects that nobody touches; 75 is about 83. Merging the status calls (POLL-1, decided) roughly doubles both.
- **Chat.** 30 turns at once are fine. With 45, a page read waited up to 4.6 s; with 80, a turn took twice as long. The likely cause is that each turn holds one of 40 shared places while it waits for the model. Step 1 addresses that.
- **Results pages.** These are heavy. Mixed with light requests, one process answers only 4-7 a second, even with the solve elsewhere. A does not help here. The filed fix 03 does, and beyond that B or C.

## What breaks if two processes share a store today

| Part | With two processes |
| --- | --- |
| Open projects | Each holds its own copy. An edit in one is missing in the other, and the last save silently wins. |
| Edit locks | The lock itself works, because it is in the database. It is held per user, so one user's two copies are not protected from each other. |
| Solve queue | The same project can be queued in both. A process that starts marks the other's running solve as interrupted and runs its waiting ones again. |
| Live updates, logs | Visible only in the process that runs the solve |
| Chat | The conversation, stop button and approval cards work only in the process that started the turn |

## Steps for A

Each step can ship alone, and stopping after any of them leaves a working app. First, the four filed fixes: reuse the input fingerprint (03), build the island rows once (04), merge the status calls (11), load projects without blocking (12). Then:

1. Give waiting chat turns their own places. Small.
2. Make a solve a closed step: a folder with the inputs goes in, a folder with the results comes out. It still runs in the server. Results and everything the project remembers must be identical. Medium to large.
3. Run that step in a worker process for queued solves, with the log, progress and stop button. Off by default. Large.
4. Do the same for solves the assistant starts directly and for the AC load flow, then switch it on for servers. Medium.
5. Test it in the packaged desktop apps, then switch it on there. Small to medium.
6. Move the other long jobs (grid runs, campus and guided studies). Large, may be split.
7. Allow several solves at once, with a limit per organisation and on memory. Medium.

**What stays the same.** The network can't be edited while it solves, the solve includes unsaved edits, and solver settings changed meanwhile are kept for the next solve. The server alone checks who may change a project, when the solve starts and again before it saves the result. The worker is given one job folder and no database connection or keys.

**Not solved by A.** An update or a crash of the server itself still interrupts everyone, and unsaved edits are lost, as today.
