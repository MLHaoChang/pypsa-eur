# NoRFeUQT: plans and conditions for later work

State of 31 December 2026. Nothing here is started. The answers came by message, so this is their only copy in Git. New building goes through the coordinator.

## 1. Issue 78, next steps mark themselves (`.scratch/dc-template-study-chain/issues/78-stage-records-on-the-base-project.md`)

Order, one PR each: time base, planning, dispatch, dynamics, report. Pattern to copy: `services/study_chain/load_record.py`, `run_record.py`, `study_record.py`.

### Time base: GO from the planning lead (6), GK A2 (14) and GK app (9), 29 December

Facts: the main optimisation always runs on the network's own steps. `lf_time_base=monthly_linked` is used only in inner rounds of the sizing loop; the tail of a year-by-year run uses clustered weeks (`lf_aggregate_future`). `time_base_fidelity.build` refuses partial months. Most templates hold one week, repeated.

| Case | The step reads |
|---|---|
| A. A real full year, no chosen days | does not apply, worked out on read |
| B. Part of a year | done, goal not decided; the run stores which days, hours and weight |
| C. Chosen days beside a full year | comparison stored; up to 3 % off is reached, above is missed |
| D. Clustered tail of a year-by-year run | not decided |

An own button starts the comparison.

Planning lead:
1. Words for B: "The project covers one week and repeats it for the whole year. Other weeks can have more load or less wind and sun. It has no full year to compare with." The days are read, no template is named.
2. 52 copies of a week are not a full year. Reuse the reader of #3155. How many equal weeks count is for GK A2 to rule.
3. Nothing changes over the year (constant load, no weather, no price series): done, with that reason.
4. The step never helps an integrated run to "Validated".

GK A2:
1. Compare the days the project's sizes come from, and say which. Optimised on the whole year: reached, because every hour is in. Not decided where the current run used others.
2. No wind or sun: 0 and 0 is no error; 0 in the year and more in the days is missed.
3. Name the 3 % as an assumption, and the direction: a peak below the year's may make the sizes too small.
4. Beside "reached": "Cost and what the storage moves are not compared here."
5. Tests: 2.9 and 3.1 % on the peak, lower and higher; no renewables; a full-year run; a week times 52.

GK app:
1. "Does not apply" is cheap on read; time of `GET /flow` before and after on the largest template.
2. A job slot like the load profile's, tied to project and folder; delete or rename during the run brings no folder back.
3. Inputs pinned at the start and compared at the write; changed means an attempt, not a mark.
4. A stored field of another form reads "not known, check again".
5. The pins hold steps, weights and series after growth multipliers and scenario, or the text says why not. Prices are not pinned.
6. The report shows the stored result with its date, and says when it no longer matches.
7. An old project reads "not run"; nothing is rewritten on read.
8. Viewers see the state without the button; the server refuses them.

"Not decided" shows wherever the chain is summed up, never as reached, and says how to decide it.

### Planning

- Only a higher firm floor makes it out of date, beside its own inputs (project data, prices, time base).
- A missing, stopped or outdated reliability result asks for nothing; the reason says that no floor was used, and the chain does not read as finished.
- A floor that counts any machine at its good case for want of a bad one is refused; test it (GK A2). This PR goes to GK A2.
- Tests: higher, equal and lower floor; sizes changed by hand; reliability never run; optimise, study, optimise again on the same inputs: both stay done.

### Small PRs of their own

- The load profile is made for the battery marked for smoothing first (issue 78, 3a).
- The study basis names the connection's bus for every template (`poc.bus`).
- The load run for own networks without `dc_load.spec`.
- Issue 89: the load profile's card does not show that the grid study's screen failed.
- Where a failure range cannot be read, the reliability step blames the diagram's critical bus; name the range instead (GK A2, optional).

## 2. Fault to file: `gridspine/static/campus_reactive.py`, `settle`, says "converged" when it is not

After its last round (`max_iter`) short of the band's edge the search still returns `ReactiveResult(True, ...)`. Seen on 24 December at hour 18: 27.49 Mvar against a band of 26.60, with 25.56 possible. Named by GK A2 on #3309; the code still reads so on master 20b89ef8. I filed no issue. Fits session_01G7qCumsBwwr3v9eR6JHCau (grid studies).

## 3. Issue 09, a generating plant's own reactive requirement: GO from GK GridSpine (12), after #3269

Two PRs. The operator sets the profiles (EU 2016/631); the tables give only the widest range.
- Without the operator's profile the row reads "not checked"; no assumed power factor.
- Storage alone: not checked. With PV or wind at the same connection the entered profile covers the whole plant.
- Keep 0.3287, with its secondary source on the row, for inverters only; synchronous machines: not checked.
- One profile per connection point. The check at the connection solves the hours as one batch.

## 4. G4, backup sizing out of the data-centre module: after #3186 and #3243

- PR 1 moves `dc_backup.py` to `adequacy/backup_sizing.py` with no change (proof by syntax tree; monkeypatches repointed). PR 2 changes the callers.
- Tests: it imports neither `project_templates` nor `DC_TEMPLATES`; by hand: `unit_mw`, spares by tier and off the grid, a genset as a Link ("not shown"), two connections, solved and unsolved plan, a genset retired before the period. Finance review only if a cost moves.

## 5. MATPOWER, second slice: the generators' active power

It must not change an optimised dispatch: test with a `p_set` series, and take a proposal to the gatekeeper if a static `p_set` cannot meet that. A refused infinite load or unknown bus names its row. Issue 03 stays open until then.

## 6. Small, for the next PR that touches the file

- A test that `judge_pack`'s header carries `incomplete`; the docstring of `seq_writer.py`.
- Words agreed with UX after #3121: "The load kinds were left out, because the project's site data could not be read. Set them in the campus file."
