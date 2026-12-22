# Appendix to the several-processes design

For the people who build and review it. The decision page is [design.md](design.md). Paths are relative to `pypsa-gui/backend`, lines are at #3058 `48c53f14`. [facts.md](facts.md) is the full list of in-memory state; "checked" below means I read that code myself.

## 1. Measurements

One 4-CPU, 16 GB cloud container; SQLite; Python 3.12 virtual environment, not the pixi one. The clients ran on the same machine and shared one user. One run per figure. "Own process" was simulated by letting a second, fully separate server with its own store run the same solve. It therefore includes the competition for the processor, but not the hand-over of inputs and results.

| Measurement | Result |
| --- | --- |
| Light requests, idle, 5 / 20 / 50 clients | 80 / 79 / 80 per s; p95 0.10 / 0.35 / 1.1 s |
| Same, staged microgrid solving in the same process, 5 / 20 clients | 14.8 / 14.3 per s; p95 1.5 / 7.6 s; slowest 5.3 / 14.2 s |
| Same, solving in another process, 5 / 20 clients | 73.7 / 77.3 per s; p95 0.10 / 0.34 s |
| The solve during these runs, same / other process | 37-39 s / 31-34 s |
| Staged microgrid solve alone | 36 s; staged hydrogen 12.7 s from request to finish |
| Both at once in one process (`PYPSA_GUI_MAX_CONCURRENT_SOLVES=2`) | 51.5 s |
| Two microgrid solves in two processes | 35.8 s |
| Two servers, 20 clients each | 74 + 76 light requests per s |
| Light and results requests mixed, one server, 4 / 20 clients | 5.2 / 6.6 per s |
| Same, 4 clients, solve in another process | 3.8 per s |
| Chat, stub model that answers after 6 s, 1 / 10 / 30 / 45 / 80 turns at once | median turn 6.4 / 7.3 / 7.4 / 8.0 / 12.8 s |
| Slowest status read during those turns | 0.1 / 0.7 / 0.9 / 4.6 / 4.5 s |
| Memory of a freshly started server | 443 MB |

- The performance review (`.scratch/performance-2026-12-22/` on master) measured the same effect on a faster setup: 110-140 a second idle, 18-23 during a solve, and about 14 for the mix. Its peak for a solve of 8,760 hours was 1.6 GB for the whole server.
- A few requests in the mixed results runs returned an error. I did not look into the cause, so read those rates as rough.
- Users: an open project sends 54 requests a minute. 14.5 per s is 16 projects, 75 per s is 83. With at most 25 a minute after POLL-1 it is about 35 and 180. These are projects left open; people who read results or edit need more.
- The 40 places are the default thread limit of the web framework (anyio `CapacityLimiter(40)`), and the app does not change it (checked). `routers/chat.py:2229` streams each turn through that pool. That this causes the delay is inferred from the step between 30 and 45 turns.
- Not measured: Postgres, many people editing, real models with tool calls, studies and grid runs in a separate process, and the hand-over itself.

Scripts: `scripts/api/` of the performance review. `conc.py` was changed to start the solve on a second server; the chat test used `smoke/stub_openai_endpoint.py` with `STUB_REPLY_DELAY_MS=6000`.

## 2. Facts the design rests on

| Fact | Where | Checked |
| --- | --- | --- |
| Open networks are a dictionary in the process; which project a session has open is in the database | `services/pypsa_service.py:51-62`; `db/models.py:211` | yes |
| Saving compares nothing with the file on disk (no version, hash or time) | `routers/projects.py`, save path | searched, none found |
| The temporary name of an atomic save is fixed (`<file>.tmp`), so two processes would share it | `services/atomic_io.py:42` | yes |
| One active job per project is enforced in memory only | `services/solve_queue.py:559` | yes |
| At start, every `running` row becomes interrupted and every `queued` row is queued locally | `services/solve_job_store.py:500-534` | yes |
| The edit lock is a database row per user, with a 120 s lifetime | `services/project_locks.py:42-96` | yes |
| Chat sessions and logs are in memory | `harness/session.py:749,859`; `routers/simulation.py:25` | yes |
| The login throttle counts per process | `security.py:110-125` | yes |
| A captured solve already runs on a private copy of its inputs and is written back only if the project is unchanged | `services/solve_capture.py:126`; `services/solve_queue.py:1533` | yes |
| Only solves admitted by a harness run envelope use that path today | `routers/solve_queue.py:199-210` | yes |
| `get_network()` appears on 223 lines of the backend | search | yes |
| The app already starts child processes, also in the packaged build (`freeze_support`) | `services/model_import_service.py:412`; `desktop/gui.py:127-135` | code only; no packaged build was run |

## 3. Rules every option must keep

1. Whichever process answers a request checks the session, the account and the project access against the shared database, on that request. No process answers from its own cached session or membership, and access decisions are never passed between processes. Signing out, disabling an account or removing a member takes effect everywhere.
2. A network in memory is not proof of access. Finding a project there never replaces the check.
3. At most one process holds a project's editable network. Before another takes over, the first has saved or given up its copy and can no longer write to the folder. The hold carries a number that the writer checks at the moment of writing; a time limit alone is not enough.
4. A lock inside a process protects only that process. Loading, saving, eviction, Save As over another project, and appending to the chat history need an owner or a shared lock.
5. An unsaved draft belongs to one session and is never served to another, also not after a request moves to another process.
6. Long-running work (solves, studies, chat turns, log streams) keeps its project from start to end, and notices when access ends while it runs.
7. If the shared store or the ownership record is out of reach, a write is refused. No process decides alone.

## 4. Option A in detail

**Shape.** The server stays the only owner of projects, jobs, sessions and access. A worker is started with `spawn`, is given one job folder, and is given no database connection or keys.

**What the worker inherits.** `spawn` passes on every environment variable, and the server's hold the provider keys (`services/app_secrets.py:311-317`) and possibly `DATABASE_URL`. So the worker starts with an allow-list of variables, as `child_env` in `services/site_scene/blender_worker.py:374` does, and does not run the start-up code that loads `.env` or the app secrets. Some solves would fail without two additions. The licence variables of the solver this job uses are passed, each by its exact name (never a pattern), and their values never appear in a log, an error or the results folder. The switch for custom code (`PYPSA_GUI_ALLOW_USER_CODE`) is passed only for a job whose custom code the server has approved.

**Not a security boundary.** The worker runs as the same system user, so custom Python in a solve (`extra_functionality_code`) could still open the server's files. Today's gate stays: the operator's switch plus an organisation admin, checked by the server before it hands over the job.

**One worker per job.** A warm worker has loaded code only. It takes one job and then ends, so nothing of one organisation's solve reaches the next. It must be able to start child processes itself, because the binary process check does (`services/solver/process_uc.py:790`).

**Access at both ends.** When the job starts, the server checks that the person who queued it may still write the project (`_enqueuer_may_not_write`, `services/solve_queue.py:328`, does this today). Before saving the result it checks again, under the project's locks, and reads the project and its folder from the database at that point. If access has ended, nothing is saved and the job says so. A direct run has no queued job, so its hand-back checks the person who started it in the same way. A log stream ends when its reader loses access.

**Job folder.** Only the server's account can read it. It has a random name, is never part of an export or a copy of the project, and is removed after every kind of end. The start-up clean-up removes what a crash leaves.

**Claim.** Before the capture, the server claims the open project as a queued solve does today (`status=running` with a live thread), and first opens and registers it if nobody has it open. It holds the claim until the hand-back has ended, on every way out. The captured path of today skips this: the gatekeeper's test edited the network during a captured solve and got 200, against 409 for an ordinary one.

**Input.** Build on `solve_capture`: network, settings, series and side files with a sha256 list. For an ordinary queued solve the capture is taken when the job starts, not when it is queued, so unsaved edits stay included as today. Its file list (`sidecars()`) is not complete: `adequacy_common_cause.json` is missing, so the worker would see a project without common cause groups (read in code). Step 2 therefore needs a check that a solve opens no project file outside its job folder.

**Solver settings.** They can be changed during a solve, and today both the result and the new setting are kept. The captured path would throw the result away (`inputs_changed`). So the hand-back leaves the solver settings out of its comparison: the result is saved with the settings it was solved with, and the user's new setting stays in the open project.

**Output.** The solved network, the solve snapshot, the side results (`RESULT_STATE_KEYS`), diagnostics, and the run evidence input. A failed solve must return its diagnostics too, because users read them today.

**Nothing from the worker is trusted.** The server takes only a fixed list of file names: regular files, no links, with a size limit. It reads the side results with the restricted unpickler (`routers/projects.py:580`). Storage paths are removed from log lines and diagnostics before a user sees them.

**Hand-back.** Under the project's locks, the server compares the identity (without the solver settings), puts the solved network, the listed result fields and the status onto the open project, and saves from that. `_apply_capture` can't be reused as it is, because it saves from the worker's copy and then reloads the project. The gatekeeper compared both paths and found three losses:
- a finished energy-hub study disappears from `results_state.pkl`, which shows only after a restart;
- a market pack choice that is not saved yet is cleared;
- a failed solve leaves the project `idle`, without `last_failure`, instead of `failed`.

Undo history and study records in memory survived. A test goes over every field of `ProjectContext` and `solver_state`, so that a new field fails until someone decides what happens to it.

**Direct runs.** The header's Run button already uses the queue. `POST /simulation/run` (used by the assistant's `run_simulation`) and `/simulation/run_ac_pf` do not. The first leaves its result unsaved, and that must stay so. Its hand-back therefore can't go through `_save_context`, which would also write the user's unsaved edits to disk.

**Log and stop.** The worker sends lines and progress over a pipe as JSON or plain text, never as Python objects (`Connection.recv()` unpickles, which would let a worker run code in the server). The server puts them into the same `BufferedLogQueue`, so the pages do not change. Stop asks first, then ends the worker and any solver process it started after a short wait. That is better than today, where a solve inside the solver's own code cannot be interrupted.

**Failures.** Worker crash or out of memory: the job fails with a clear message and the server lives. Server crash: the worker ends when its pipe closes, and where the system can tie it to the server it does, because a worker deep in a solver may not notice the pipe. The next start marks the job interrupted, as today.

**Start-up time.** Loading the backend takes about 5 s (performance review). Start the next worker ahead of time, at about 0.4 GB, or the shortest solves get slower.

### Steps

| # | PR | Size | Done when |
| --- | --- | --- | --- |
| – | Filed fixes 03, 04, 11, 12 of the performance review | S-M each | see each issue; 04 and 12 still need triage |
| 1 | Separate places for waiting chat turns | S | with 80 turns at once, a status read stays under 1 s |
| 2 | A solve as a closed step, still in the server | M-L | on every template plus a common cause case: network, side results and evidence equal today's, and no project file is opened outside the job folder; the field test passes; failed and stopped solves, edits and settings changes during a solve behave as today |
| 3 | Queued solves in a worker, behind a switch that is off | L | log, stop, worker crash and server crash are tested with real processes; a test reads the worker's environment and finds no key, secret or database address except the named licence variables of the job's solver; the worker has a memory and a time limit; during a solve, light requests keep at least 80% of the idle rate |
| 4 | Direct run and AC load flow, then switch on for servers | M | a direct run writes nothing to the project files, as today; the unsaved mark, undo and study records are unchanged |
| 5 | Packaged desktop apps, then switch on | S-M | a packaged Windows and macOS build solves, stops and quits cleanly |
| 6 | Grid runs, campus studies, guided studies | L | per kind as 3; its gain is measured first |
| 7 | Several solves at once | M | a cap per organisation and a limit on the memory of all workers together; no organisation can fill the queue |

Reviewers: GK for 2-4 and 6, Security for 2, 3, 4, 6 and 7.

## 5. Option B in detail

Each server gets its own database and projects folder, as the "One server per project store" section of the README on `claude/one-server-per-store` describes. Accounts, shared libraries and settings are separate too. Each server needs its own host name and its own secrets: browsers share cookies between ports of one host name, and both servers call theirs `pypsa_gui_session` (`settings.py:28`). On one host name, signing in to one server would sign you out of the other and send it your session token. Moving a project means exporting and importing it. Two such servers on one machine doubled the number of light requests (section 1).

## 6. Option C in detail

The database keeps one row per open project: owner process, hold number, lease end. A router in front reads the session's open project and forwards the request to the owner. A request that names another project goes to that one's owner. Background work stays with the owner.

1. Saves check a revision on disk and use a unique temporary name.
2. Ownership table with the hold number. Every write to a project folder checks it.
3. Queue: worker column, conditional claim, one active job per project enforced by the database. A start recovers only jobs whose owner is gone.
4. Start-up clean-ups and the harness runner leave living peers alone.
5. Chat: sessions, approvals and stop go to the owner. The chat history gets a shared lock.
6. Keys, model settings, login throttle and rate limits shared. Keys in a database must be encrypted.
7. Reports, scene proposals, change log and other in-memory jobs shared or routed.
8. The router, with live streams. It passes on the user's own cookie, never a statement that the user has access, and the servers behind it cannot be reached from outside.
9. Handover when a user switches project, and when a server dies or is updated. It must cover undo history, unsaved market pack choices and studies held only in memory, and end the solve workers of a dead owner.
10. Actions on two projects with different owners: Save As, Duplicate, compare, scenarios, and a case that reads its base project.
11. Unsaved drafts: they have no project row, so they need an owner of their own.
12. Two-process tests, then relax the one-server guard for Postgres only.

Steps 1, 3 and 6 are also safe with one process. Live voice allows one worker per folder today and would need its own step. Several machines also need a shared disk whose locks work across machines; I did not look into that.

## 7. Option D in detail

Loading a small project from disk takes 0.16-0.21 s, and 1.1 s with 8,760 hours (performance review). A light request takes about 0.014 s here. Without a local copy every request pays the load; with one, each copy must be checked for freshness, which brings back C's problems. Undo keeps up to 500 MB per project (`services/undo_service.py:48`), which would move to Redis. `get_network()` returns an object that callers change in place, so every edit path needs an explicit write-back.
