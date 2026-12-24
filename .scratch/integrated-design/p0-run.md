# Running a design (P0, second PR)

Status: in progress

For the Run page (session of the pages) and the reviewers. The code is `services/integrated_design/run.py` (start, watch, stop), `job.py` (one run around the engine) and `search.py` (the search).

## Routes

All three answer the same body.

| Route | What | Refusals (`detail.error_kind`) |
|---|---|---|
| `POST /api/projects/{name}/integrated-design/run` | starts, 202 | 409 `integrated_design_busy`, `integrated_design_unsaved`; 422 `integrated_design_refused` |
| `GET` on the same path | where the run is | |
| `POST …/run/abort` | stops it | 409 `integrated_design_not_running` |

`detail.message` is a sentence for the user. The start takes no body: the goal is the project's own (`PUT /simulation/solver_config`), read from the saved project.

```json
{
  "state": "running",
  "job_id": "…",
  "steps": [
    {"id": "baseline", "state": "done"},
    {"id": "upgrade", "state": "running"},
    {"id": "compliance", "state": "waiting"}
  ],
  "sets_done": 3,
  "sets": 70,
  "reason": null
}
```

- `state`: `queued`, `running`, `stopped`, `failed` or `idle`. `idle` means that nothing runs and the last run, if there was one, stored its result; the result itself is `GET …/integrated-design`.
- `steps[].state`: `waiting`, `running`, `done` or `failed`. `done` during a run means calculated, not stored yet.
- `sets_done` of `sets`: how many sets of units were simulated once. Both null outside the second step.
- `reason`: a sentence for the user after `stopped` or `failed`, else null.
- `ended_in`, `ended_at`: the step in which the last run ended without a result, and when; else null. A run forgets how the one before it ended.
- `started_at`: when the run under way left the queue; null while it waits.

The design has a lane of its own in the queue (DESIGN-QUEUE-1): one design at a time, and every other run goes on beside it, also one of the same project. `position` in the queue counts designs only. A stop is refused with `integrated_design_not_running` once the result is being stored.
- A stopped or failed run leaves the last result as it was. There is no resume: a new run starts from the beginning.
- The read writes nothing and does not open the project, so it can be asked every second or two.

## The critical load

It has figures of its own when the goal is about it. Value and lower end: every other load is switched off first, on the same outages. Upper end: that of the whole site, as nobody has said that the site switches the others off, or that the critical load can do without them (its cooling, for example). So a goal is reached only when the whole site keeps it, and missed only when the critical load alone does not.

## What is still missing

- Rare outages with draws of their own (issue 34), the assumed ranges (ASSUMED-RANGE-1), the campus run for the grid checks, and the least-cost sizes of a site that does not serve its load as it is (BASELINE-1).
