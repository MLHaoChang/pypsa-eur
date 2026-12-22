# What lives in the server process today

Status: raw material for the design (ONE-PROCESS-1, step 2). The design itself is not written.

Collected by a helper agent from the code of branch `claude/one-server-per-store` (its first commits, on master `c36b9dcf`), 22 December 2026. Paths are relative to `pypsa-gui/backend`. The author has not re-checked the lines: check each one the design relies on. `[I]` = inferred. "Diverge" = the effect if two processes served one store.

As of 22 December 2026, #3055 and #3058 are open. #3055 saves the holder's unsaved edits before someone else opens the project and refuses the opening when it cannot; it also puts more netCDF work under the process-wide lock. #3058 contains #3055 and copies the chat history on every save under another name instead of moving it (`routers/projects.py`, `services/pypsa_service.py`, `harness/history.py`).

## 0. Today's guard
| Fact | Where |
|---|---|
| Startup takes the database lock and the projects-root lock for the process lifetime. Requesting >1 worker is refused. | main.py:625; services/app_workers.py:334-360 |
| SQLite: lock file beside the DB. Postgres: transaction advisory lock, re-checked every 15 s and re-taken if lost; "two servers" is only logged, the process is not stopped. | app_workers.py:249-276; services/postgres_store_lock.py:27,34-37,108-133 |
| The folder lock may be taken late if the folder does not answer (server starts anyway). | app_workers.py:279-331 |
| Extra per-folder `.worker.lock` for durable conversations. | app_workers.py:139-161 |

## 1. Open networks
| Fact | Where |
|---|---|
| Registry: class dict `_contexts`, plus `_active` and `_study_owned`. Key is `org:uuid`; unbound falls back to name; drafts use `scratch:<session-id>`. | services/pypsa_service.py:51,62,69; services/project_context.py:328-330; services/active_project.py:42-47 |
| The pointer is a DB column (`sessions.active_project_id`), re-authorised on each resolve. The network itself is in process memory. | active_project.py:65-84,103-129 |
| Bound twice per request: middleware (context, box, slot, scratch) and an async app dependency. | main.py:1002-1011; deps.py:39-81 |
| `get_network()` resolves turn cell → request ContextVar → `_active`. A chat turn pins a shared cell. | pypsa_service.py:314-319,493-494; routers/chat.py:1988 |
| Cold load: per-key hydrate lock, then build/register. | pypsa_service.py:1378-1427 |
| Context fields: network, identity, transient_rows, solver_state + lock, undo, results_unsaved, network_revision, input_generation, last_interacted_at, mutation_lock, write_epoch, chat_state, user_ts, user_ts_meta, user_ts_unreadable. | project_context.py:158-308 |
| Solver state holds the worker thread, stop_event, log_queue, results, the `solve_snapshot` network and the study records. | project_context.py:341-344, 721-851 |
| Undo is pickled netCDF bytes in memory only: 20 steps / 500 MB. | services/undo_service.py:48-49,131-143 |
| Mutators: HTTP writes under `/api/network/` and `/api/io/` (undo push, revision bump on 2xx); chat tools; `reset_network`/`set_network`; solves; undo; load; `clear_dispatch` after edits. | main.py:145,1220-1243,1296-1306,1347-1356; harness/loop.py:4246-4259; pypsa_service.py:538,763 |
| Eviction: LRU, cap 5. Protects the active context, all live DB sessions' projects, queued/running jobs in THIS process's queue, and running studies. Victim is saved first; a failed save is logged and its edits are lost. | pypsa_service.py:86,1145-1188,1224-1307,1310-1366 |
| Saved when: explicit/auto save POST; eviction; registry replacement; before a reload displaces a dirty context; queued solve completes. Also snapshot, study, handover and fork routes (call sites only grepped). | routers/projects.py:2751-2829, 4333-4339; pypsa_service.py:1108-1109; services/solve_queue.py:1933 |
| Files saved: network.nc, solver_config.json, results_state.pkl, solve_snapshot.nc, user_ts.json, metadata.json. Each file is replaced atomically, but not as one set. The temp name is fixed (`<file>.tmp`), so two processes would share it. | projects.py:3404-3407,3465,3500-3505,3518-3520,3537-3541,3612; services/atomic_io.py:42-45 |
| **No version/etag/hash/mtime check of network.nc before save.** Checks: `expect` vs the in-memory bound name; cross-project overwrite; empty network over a non-empty one; solve/study in flight. | projects.py:3090-3200,3314-3332 |
| A resident context is returned with no comparison to disk. `network_revision` is stored in metadata.json but only read at hydrate. | active_project.py:103-105; projects.py:3627,628-634,4016 |
| Exception: captured queue jobs compare identity, revision and sidecar hashes, but against the *resident* context if there is one. | solve_queue.py:1552-1586; services/solve_capture.py:117-123,201-205 |

## 2. Results
| Stage | Where |
|---|---|
| Foreground `/simulation/run`: results go to the network + solver_state and the context is marked unsaved. Nothing here saves the project. | routers/simulation.py:1662-1715 |
| Queue solve: saves the whole project on success. Failed/aborted results stay in memory. | solve_queue.py:1932-1945 |
| `results_state.pkl` holds only `RESULT_STATE_KEYS`; only a finished EH-study record is mirrored. | project_context.py:347-387; projects.py:3493-3505 |
| Study records (`fmea_sweep`, `frontier`, `mc`, coupling/margin loop, front…) are solver_state keys outside that list, so not in the pickle; status GETs read memory. | project_context.py:433-435; routers/results.py:1768-1779 |
| Run evidence manifests/markers are on disk, but "running" with no entry in this process's `_LIVE` reads as interrupted. | services/run_evidence.py:84,387-410 |

## 3. Solve queue
| Topic | Fact | Where |
|---|---|---|
| Memory | `_jobs`, `_order`, FIFO `_q`, `_running_ids`, dispatcher threads, pause/drain events; per job: stop_event, log_queue, cancelled | solve_queue.py:352-388,264-287 |
| Table | id, project_id/key, storage_dir, kind, status, owner, solver_config, capture, objective, solve_time, condition, error, timestamps, dismissed_by. No worker/lease column. | db/models.py:216-277 |
| Uniqueness | One active job per project, checked in memory only | solve_queue.py:509-524,559-578 |
| Persistence | INSERT DB error is logged and swallowed; the job still runs from memory. Status updates are read-then-write, refusing only terminal→non-terminal. | services/solve_job_store.py:93-109,153-176 |
| Claim | In-memory status change under `_lock`, then mirrored. No conditional DB claim, no DB polling. Concurrency cap (default 1) is per process. | solve_queue.py:76,1099-1125,1183-1226,1644-1677 |
| Boot | Marks EVERY `running` row interrupted; re-queues EVERY `queued` row locally. A second process would do this to a live peer's jobs [I]. | solve_job_store.py:510-534 |
| Cancel | Queued: flag. Running: `stop_event.set()`. Job not in this memory → None. | solve_queue.py:622-678 |
| Listing | Local jobs plus *terminal* DB rows only; a peer's live jobs are not shown | routers/solve_queue.py:768-790 |
| Logs | `BufferedLogQueue`: memory, 5,000 lines, fan-out subscribers | routers/simulation.py:59-154 |
| Hand-back | Solves the resident context in place, or hydrates and registers one. Captured job: private context, save to disk, rehydrate the resident. | solve_queue.py:1716-1762,1868-1945,1533-1586 |
| Captures | Files on disk in `.harness/captures/<id>` with a sha256 manifest; removed after the run; boot sweep | solve_capture.py:33-34,126-169,179-198; solve_queue.py:2010-2015 |
| Kinds | solve, gridspine, campus, profile_gen, blender_scene, ic_sensitivity, scenario_bundle, mix_comparison | solve_queue.py:140-176 |

## 4. Locks
**In-process only**
| Lock | Where |
|---|---|
| `mutation_lock` (= `get_lock()`), `solver_state_lock`, `transient_lock`, WriteEpoch condition, undo locks, chat lock | project_context.py:189,201,252,60,133; undo_service.py:75-76 |
| `_registry_lock`, hydrate locks | pypsa_service.py:131,188-189 |
| netCDF/HDF5 I/O: one Lock per process. Protects the library, not files, against other processes. | pypsa_service.py:102-113 |
| user_ts | services/user_timeseries.py:257 |
| Harness run hold on a project (HTTP writes get 409): dict only | services/harness_locks.py:19-39; main.py:1051-1054 |
| Task-file `_LOCK`. Runner updates add a file lock; other task writes (e.g. claim/release) use only this lock. | services/assistant_tasks.py:21,92,108; harness/runner.py:115-126,612 |
| Study store; site scene; campus; grid limits; IC sensitivity; gridspine capacity | services/study/store.py:41; services/site_scene/store.py:49-63; services/campus_electrical_service.py:180-187; services/adequacy/grid_limits.py:54-69; services/ic_sensitivity.py:955-961; services/gridspine_service.py:954-960 |
| Flow scope; chosen sheet; app secrets; sensitivity record | services/flow_scope.py:320; services/compare/chosen_sheet.py:43; services/app_secrets.py:131; services/finance/sensitivity.py:167 |

**Cross-process**
| Lock | Where |
|---|---|
| Project edit lock: DB row, PK project_id, 120 s TTL, per USER (not session/process); skipped in local mode | services/project_locks.py:42-96; db/models.py:167-176; projects.py:1099,1135 |
| `durable.file_lock` (flock/msvcrt) | harness/durable.py:67-115 |
| – metadata.json, uploads, reports | services/project_meta.py:85-104; services/upload_service.py:508; services/reports/store.py:376 |
| – runner task lease, handover, template marker | runner.py:107-112; services/run_handover.py:162; services/template_marker.py:246-256 |
| – RAM inputs, grid compliance, chart snapshots, import previews | adequacy/ram_inputs.py:477; grid_compliance/store.py:122; reports/chart_snapshots.py:250; model_import_previews.py:132,194 (under services/) |
| – assurance artifacts, notices, series mint | services/assurance_artifacts.py:152,329; harness/loop_notice.py:120; harness/run_shipped_engine.py:521 |
| `durable.transaction` (thread lock + `.owner.lock`): event log, approvals audit, experiments, assurance records | durable.py:30-52; harness/eventlog.py:142; harness/approvals.py:81; services/experiments.py:171 |
| Leases: harness run (90 s, in task file); job holds (DB, owner replica); dream jobs (DB); durable thread (file) | runner.py:592-624; harness/job_holds.py:294-303,783-820; harness/dream.py:270-301; services/durable_conversation.py:94-114 |

## 5. Chat turns
| Topic | Fact | Where |
|---|---|---|
| Sessions | `_SESSIONS`: memory, 24 h idle TTL, max 1,000 | harness/session.py:51-56,749,859-878 |
| Turn exclusion | `_turn_in_flight` flag | session.py:241; loop.py:1407-1432 |
| Admission | Generation/lease/seen ids in memory | services/utterance_admission.py:59-67,213 |
| Approvals | Tokens, decisions, events in memory (300 s). Token from another boot → 410. Disk holds only an audit trail. | session.py:36,63-90,388-423,448-451; approvals.py:74-127 |
| Disk | Event log `<app-data>/chat-events`, flushed at turn start/record/end; next seq is cached per process | eventlog.py:67-82,101-117,201-256 |
| Project transcript | `chat.jsonl` append + rotation under the in-memory context lock only | harness/history.py:378-406,432-448 |
| Resume | GET history can rebuild from the event log; no resume call in `/stream` | chat.py:1429-1431 |
| Stop | Abort sets the in-memory event; unknown session → `ok:false` | chat.py:2458-2490 |
| Replica pin | Memory-only field. Another process has no session object, so it gives "unknown session" or mints a new session pinned to itself; `wrong_replica` cannot fire for a peer's ordinary session [I]. | session.py:844-856,904-924; chat.py:1737-1752,1994-2047 |
| Replica id | HMAC of pid + boot nonce; sent as a header in hosted mode | security.py:47-61; main.py:1397-1403 |
| Runner | Scans all projects' task files and leases runs. In-flight threads, live cards and holds are in memory. | runner.py:402-410,467-545,592-614 |
| Runner boot sweep | Runs `lapsed_ok=True` recoveries with no check of the run's lease in this function | runner.py:520-545 |
| Native actions | "running" and not in this process's `_LIVE` → uncertain | services/run_actions.py:1636-1665 |

## 6. SSE (all four `text/event-stream` responses)
| Endpoint | Source | Where |
|---|---|---|
| GET `/api/simulation/log_stream` | Context's in-memory log queue. Destructive `get`, so two readers split the lines [I]. | simulation.py:2156-2265 |
| GET `/api/simulation/queue/{id}/log_stream` | In-memory subscriber deque, 0.25 s poll; no local queue → "No log" + done | routers/solve_queue.py:509-612 |
| POST chat `/stream` | Generator runs the turn in this process; client disconnect aborts it | chat.py:1847-1864,2181-2239 |
| GET chat progress stream | Session's in-memory progress (500 kept, replay by Last-Event-ID); polled | chat.py:2645-2835; session.py:268-280,684-746 |

## 7. Live voice
| Topic | Fact | Where |
|---|---|---|
| Durable, in project file | `durable_conversations/<id>.json`: thread, speech session, budget, bridge credentials, owner replica/lease | durable_conversation.py:117-180; live_speech.py:453-475 |
| Memory | Transport, tickets, spoken, outputs, turn epochs, echo history, notices, reaper timers | services/live_speech.py:109-156 |
| Bridge | Calls carry a bearer token; checked against thread file + pinned replica + in-memory generation/tickets | live_speech.py:345-352,590-646; durable_conversation.py:827-839 |
| Budget | Reserve 1800 s media, 1800 s STT, 60,000 TTS chars; settled once in the file under in-memory `_LOCK` | live_speech.py:63-67,396-430; durable_conversation.py:26,933-1004 |
| Pinning | Wrong replica → 409. Resume may take over after the 90 s lease lapses, with a new session/episode. A non-owner process is refused even earlier by the per-folder worker lock. | durable_conversation.py:83-114,183-190,328-345,361-394 |
| Boot sweep | Closes unowned live sessions; skips a peer's unexpired lease | live_speech.py:1120-1176 |
| Default | Off unless `PYPSA_GUI_LIVE_SPEECH=1` | live_speech.py:8-11 |

## 8. Other module state
| State | Where | Diverge |
|---|---|---|
| Login throttle | security.py:117-162 | Wrong: failures counted per process |
| Chat rate bucket (off by default); dictation slots/rate | harness/ratelimit.py:24-74; services/dictation.py:33-35,108-133 | Limits multiply |
| Live-fetch slots | services/library/live_fetch.py:112-116 | Cap multiplies; the *budget* is in the DB (row lock on Postgres, live_fetch_budget.py:192) |
| Live-fetch link ids | services/library/live_fetch_links.py:51-55,141 | Wrong: id unknown elsewhere |
| Scene proposals, clarifications, picks | services/site_scene/proposals.py:54-61; chat.py:165-168 | Wrong: preview not found |
| Job handles, followers, worker futures | harness/job_adapters.py:118-120; harness/run_eh.py:62; harness/run_ic.py:32; assistant_tasks.py:23 | Wrong: status/cancel; duplicate followers possible [I] |
| Report slot (one per process) + disk marker | services/reports/report_job.py:878-881,937-966,998-1022 | Wrong: a peer's running report reads "interrupted"; two may start |
| Campus MILP, island-cut, intent-compare jobs; smoothing single-flight | campus_electrical_service.py:2973-2975; campus_island_cuts.py:376-377; compare/intent_jobs.py:17-18; solver/load_smoothing_run.py:39-62 | Wrong: status, abort, exclusion |
| Scenario-bundle `_PENDING`; study `_REFUSED` | services/study_chain/bundle_run.py:79,615-622; services/study/runner.py:156-169 | Wrong status |
| Change log (500 entries, memory) | services/change_log_service.py:28,97-143 | Wrong: partial history per process |
| Skills registry | harness/skills/registry.py:130-150 | Stale until each process reloads |
| Secrets | app_secrets.py:311-317,448-463 | Wrong: a saved key updates only this process's `os.environ`; file writes can lose an update |
| LLM profiles/active/roles | services/llm_config.py:544-600,685-751,858-866 | File re-read each time; concurrent writes can lose an update [I] |
| Local settings | local_settings.py:45-60,134 | File re-read, no cache seen |
| MCP client connections | harness/mcp_client.py:588-609 | Harmless; child processes duplicate |
| MCP server sessions, token, in-flight | harness/mcp_server.py:41-47,61-94,148-192 | Wrong: token/session differ; last process to boot overwrites the endpoint file. Local mode only (routers/mcp.py:32). |
| Email outbox | services/email_service.py:101-118 | Append list only; SMTP is sent inline. Harmless. |
| Dream worker | dream.py:287-301,808-839; db/models.py:433-439 | DB conditional claim + trigger-key index: safe by design; the wake is local |
| Shutdown gate; queue pause | services/shutdown.py:79-99; solve_queue.py:725-736 | Affects one process only |
| Boot sweeps: forks, imports, memory | main.py:668-711 | Fork sweep could remove a peer's live fork [I]; body not read |
| Baselines, control reruns, evidence, readiness, representative periods, provenance, OSM | results/baseline.py:260-282; control_strategy.py:319; workflow_tools.py:324; flow_service.py:231; time_aggregation_service.py:85; provenance_graph/runs.py:125; osm_suggestions.py:119-121 (under services/) | Harmless [I]: only the baseline key was read (content hash) |

Not opened in detail: harness/continuation.py, research.py and run_explore.py (turn registries seen as declarations only), gridspine internals, and the study runners' per-stage disk writes.
