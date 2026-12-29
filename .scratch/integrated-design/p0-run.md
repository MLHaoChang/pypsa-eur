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
- A stop also ends a solve under way. A run that takes longer than 10 hours is ended the same way and reads `failed`, because one lane serves all projects.
- `failed` with `ended_in` null: what the project stores about its design is damaged. The start is then refused with the same sentence.
- A stopped or failed run leaves the last result as it was. There is no resume: a new run starts from the beginning.
- The read writes nothing and does not open the project, so it can be asked every second or two.

## The site as it is today

The comparison starts from the site as it is today, and the search starts from no upgrade at all (BASELINE-1). Where that site does not serve its load even when nothing fails, the result says so, and:

- the yearly cost of a set is that of running the whole site plus the investment in its upgrades. Only the difference to today is "not known";
- the note names the sizes with the lowest yearly cost that would serve the load, as a comparison and not as a part of the design.

The yearly cost names the wear of battery cells as a part of its own: no payment, but the extra for replacing them sooner. Every unit is annualised at the project's rate after inflation, a second transformer too.

## The ends of the range

- **Good end:** every battery helps whenever load is short, also while the grid connection is in service. Off the grid, where that figure counts, a battery helps as the rule of the simulation says. Each group of machines of one kind takes 8 % off, because failures that come together can also lower the hours where all of them are needed.
- **Bad end:** the faults of known size. What is left spares a breaker only where it carries all loads at once in every hour, or where it lies on no path from a source to a load. A link counts by what it can bring in that direction, so one that only sells to the grid is no supply.

## The critical load

It has figures of its own when the goal is about it. Value and lower end: every other load is switched off first, on the same outages. Upper end: that of the whole site, as nobody has said that the site switches the others off, or that the critical load can do without them (its cooling, for example). So a goal is reached only when the whole site keeps it, and missed only when the critical load alone does not.

## The rule for running without the grid

Where the project's optimisation is held to its rule for running without the grid, the dispatch of every set is too, though all sizes are fixed (`normal_operation.dispatch`). The running cost and the grid checks come from the same rule for the same units.

- A set that cannot keep it, also the site as it is today, gets the dispatch without it. It breaks the rule, with the reason, and never reads as a site that does not serve its load. Where the solver gives no answer, it is "not judged".
- Its running cost then leaves the reserve out, and the result says so.
- Frequency limits that do not lie around the site's frequency (47.5 to 51.5 Hz at 60 Hz) prove nothing: "not decided".
- A project that switches the rule off gets no reserve on purpose, and the check says so.

## The grid checks

The campus study runs once, on the chosen set, on a private copy (`grid_checks.py`). Its electrical model is drafted from the design, so the equipment in the project's own campus file is not used. The frequency is, and so are the fault levels, R/X and voltage of the grid connection and the power factors of the loads where their source is stated. Those are kept among the result's inputs, so a later change of one shows there.

- **Counted:** each row of the study's compliance table, running without the grid (every hour), and the loss of one unit or branch (every hour, with the worst hour of each kind of failure).
- Also counted, where the grid code asks for it: the reactive power of each inverter against the curve of the grid code.
- A question that the grid code does not ask is named in the reason and counts neither way.
- The loss of the only grid connection is answered by the check of running without the grid. Without such an answer it is "not decided".
- Without settings for running without the grid, that check was not made and the result says so. On a site without a grid it is "not decided", so the grid checks do not pass.
- A loss that splits the site without cutting off a load is "not decided": whether the part that is cut off can run alone is not judged yet.
- Frequency limits that a user applied to the site of today (`island_cuts.json`) are not used for the design.
- **Not counted, each named with what it found** under what the result leaves out: voltage stability, torsional interaction, system strength, harmonics, dips, restart, and the moment in which the grid is lost.
- The study also tries other power factors of the loads. A check that passes only with the assumed one says so in its own words, and still passes.
- The code of every step of the design and of the whole campus study is among the rules of a result, so a changed check puts an old result out of date.
- A study that refuses or breaks off gives "not decided" with its reason.

## What is still missing

- Rare outages with draws of their own (issue 34), the assumed ranges (ASSUMED-RANGE-1), and the least-cost sizes of a site that does not serve its load as it is (BASELINE-1).
