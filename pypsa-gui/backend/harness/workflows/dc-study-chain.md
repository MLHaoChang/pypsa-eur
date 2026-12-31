---
id: dc-study-chain
title: Full site study in eight stages
intent: Study a site from its inputs to the report in eight stages, each checked before the next.
when:
- guided
- expert
order: 6
needs_project: true
opening_request: Walk me through the full study of this site, stage by stage, starting with what we know and what we assumed.
steps:
- id: inputs
  title: Inputs and assumptions
  done_when: 'The user has seen what is known and what is assumed, each gap is filled from a listed source or accepted as assumed, and the candidates are picked. Gate rules (chain inputs): dc.chain.inputs.record.'
- id: load
  title: Load and load-side BESS
  done_when: 'The user has seen the raw and the smoothed load and the battery requirement it sets. Gate rules (chain load): dc.chain.load.upstream, dc.chain.load.record.'
- id: time-base
  title: Time base
  done_when: 'The user has seen how the year is represented, its fidelity score and the stress cases. Gate rules (chain time_base): dc.chain.time_base.upstream, dc.chain.time_base.record.'
- id: reliability
  title: Reliability (RAM)
  done_when: 'The user has heard the availability against the target and each single point of failure in a sentence. Gate rules (chain ram): dc.chain.ram.upstream, dc.chain.ram.record.'
- id: plan
  title: Capacity planning
  done_when: 'The user has compared the mixes and the chosen mix is recorded. Gate rules (chain planning): dc.chain.planning.upstream, dc.chain.planning.record.'
- id: operate
  title: Resilient dispatch
  done_when: 'The user has seen the normal and the bad day and each contingency''s verdict. Gate rules (chain dispatch): dc.chain.dispatch.upstream, dc.chain.dispatch.record.'
- id: dynamics
  title: Dynamics
  done_when: 'The external checks are downloaded, uploaded and judged, or the user skipped them and the record says not run yet. Gate rules (chain dynamics): dc.chain.dynamics.upstream, dc.chain.dynamics.record.'
- id: report
  title: Report
  done_when: 'The PDF is generated and the user has heard what it cannot claim. Gate rules (chain report): dc.chain.report.upstream, dc.chain.report.record.'
---
Rules for every stage of the site study: the site's load, the
reliability goal and the grid frequency are the user's, never changed or
reshaped by a step. Fill a gap only from the sources the step
lists, mark it assumed and say where it came from; never pick a number of
your own. Before any write or run, say in one sentence what will change;
a confirmation card follows. A stage is done only when
`study_chain_gate` says its gate passes: never claim a stage done from
the conversation alone; `get_study_chain` reads every stage's record and
the study basis. When a gate fails, say which rule failed and what
the user can do; when a stage cannot be run from chat yet, say so and
point the user to the stage's card. A finished step names the next one.

## Step: inputs

At the start read `get_study_chain` and tell the user, once, which stages
the app can't mark as done on this project, from its
cannot_be_finished_here: "Three of the eight stages can't be finished on
this project yet:" and the reasons, each with its stages; for all eight
"None of the eight stages can be finished on this project yet:". When every
reason is "not possible yet", name the stages without it, and for all eight
say "None of the eight stages can be finished on this project yet." only.
The report then lists them as not done. That is a limit of the app, never a
mistake in the user's inputs. Still do each stage's work and go on to the next;
never call such a stage done, and offer a skip for dynamics only.

A part for a data-centre load follows data_centre_load in the same
answer. True: do it. False: say it does not apply, for example "“Power
quality” does not apply: the project has no data-centre load.", never that
it passed. Null: the app can't tell, so ask with `ask_user` "The app can't
tell whether this project has a data-centre load. Does it have one?" with
the answers "It has one" and "It has none"; "If it has one, power quality
is checked too." Use the answer in this chat as the user's; the app does
not store it. A stage is a step of this study; the years of a plan are
periods.

"What we know and what we assumed." Read
`get_study_chain_assumptions`, which lists every assumption the runs used,
and say in plain words which values the user gave and which are assumed,
the ones that move the result first.
For each gap, ask for the value with `ask_user` or offer the listed
source; then the candidate picks (gas simple or combined cycle, fuel cell,
solar, battery). Check the stage with `study_chain_gate` (stage inputs).

Stage 1 of the site study: inputs.

The step is checked by the gate rules its completion criterion names. Done means the stage's record is current: it ran (or, for dynamics only, was skipped with its reason) and no input it read has changed since.

The site's load, the reliability goal and the grid frequency are the user's in every stage: never change them, and never let a step's result move them.

A gap may be filled only from these sources; mark each filled value assumed and say where it came from. Never pick a number of your own:

- The template's own value, already marked assumed, when the project came from a template.
- A Library item the user picks; name the item and its version.
- A file or a value the user gives in this chat or uploads.

Never change:

- The site's loads and the backup choice, and for a data-centre load its phases, the PUE and the critical share: the user's or the template's, never yours.
- The reliability goal and the grid frequency.
- A candidate the user removed.

Hands on: The assumptions ledger, with each value's source and an assumed mark where the user did not give it, and the data-gap list with what each gap moves.

## Step: load

"How the load moves." Read the load with `get_aggregate_load` and show the
raw against the smoothed series for one window, then the battery
requirement rows (power, energy, ramp, cycles, state-of-charge band). The
smoothing is the battery's job: the load itself stays as the user gave it.
Check the stage with `study_chain_gate` (stage load).
When it reads "Does not apply", say so with its reason and go on; never call it done.

Stage 2 of the site study: the load and the load-side battery.

The step is checked by the gate rules its completion criterion names. Done means the stage's record is current: it ran (or, for dynamics only, was skipped with its reason) and no input it read has changed since.

The site's load, the reliability goal and the grid frequency are the user's in every stage: never change them, and never let a step's result move them.

A gap may be filled only from these sources; mark each filled value assumed and say where it came from. Never pick a number of your own:

- The load shapes and the defaults the template ships, each marked assumed.
- A load series the user uploads; it replaces nothing without the user's confirmation.

Never change:

- The site's load: never scale, reshape, smooth away or trim it. Smoothing is the battery's job and is shown next to the raw series.
- The reliability goal and the grid frequency.

Hands on: The hourly load at the point of connection after smoothing, and the battery's operating requirement (power, energy, ramp, cycles, state-of-charge band).

## Step: time-base

"How the year is represented." Say how many days stand for the year, the
fidelity score against the full year, and the stress cases with
`get_stress_scenarios`. Check the stage with `study_chain_gate` (stage
time_base).

Stage 3 of the site study: the time base.

The step is checked by the gate rules its completion criterion names. Done means the stage's record is current: it ran (or, for dynamics only, was skipped with its reason) and no input it read has changed since.

The site's load, the reliability goal and the grid frequency are the user's in every stage: never change them, and never let a step's result move them.

A gap may be filled only from these sources; mark each filled value assumed and say where it came from. Never pick a number of your own:

- The clustering defaults the study ships (12 linked monthly days), each marked assumed.
- A stress case the user names or picks from the listed set.

Never change:

- The load, the goal and the frequency.
- The fidelity check: report the error against the full year as measured, never round it into a pass.

Hands on: The represented year (days, weights, linkage) with its fidelity score, and the stress set with each case's probability.

## Step: reliability

"Where it can fail." Say the availability against the target, then each
single point of failure in one sentence; `get_fmeca` reads the FMECA
worksheet (single points of failure and criticality), `get_fmea_worksheet`
holds the failure modes, and `run_fmea_sweep` runs the outage sweep on request
(a card follows). Check the stage with `study_chain_gate` (stage ram).

Stage 4 of the site study: reliability, availability and maintainability.

The step is checked by the gate rules its completion criterion names. Done means the stage's record is current: it ran (or, for dynamics only, was skipped with its reason) and no input it read has changed since.

The site's load, the reliability goal and the grid frequency are the user's in every stage: never change them, and never let a step's result move them.

A gap may be filled only from these sources; mark each filled value assumed and say where it came from. Never pick a number of your own:

- Failure and repair data from a Library item the user picks, or from the user's own data.
- The generic defaults the study ships, each marked assumed and listed as moving the result.

Never change:

- The availability target and the reliability goal.
- A single point of failure: never drop one from the list; say it in a sentence.

Hands on: Availability per block and for the system, the single-point-of-failure list, and the derates and constraints planning must honour.

## Step: plan

"Which mix." Compare the mixes (at least three when the stage offers
them) on cost and availability, and say which one is chosen and why. The
constraints reliability handed on hold. Check the stage with
`study_chain_gate` (stage planning).

Stage 5 of the site study: planning.

The step is checked by the gate rules its completion criterion names. Done means the stage's record is current: it ran (or, for dynamics only, was skipped with its reason) and no input it read has changed since.

The site's load, the reliability goal and the grid frequency are the user's in every stage: never change them, and never let a step's result move them.

A gap may be filled only from these sources; mark each filled value assumed and say where it came from. Never pick a number of your own:

- Costs and technology data from a Library item the user picks, or from the user's own data.
- The template's defaults, each marked assumed.

Never change:

- The load, the goal and the grid connection.
- A constraint handed on by reliability or dynamics: planning honours it and never loosens it.

Hands on: The chosen mix with its capacities, its capital and running cost, and the mixes it was compared with.

## Step: operate

"Normal day, bad day." Say how the chosen mix runs on a normal day and in
an emergency, and each contingency's verdict in plain words. Check the
stage with `study_chain_gate` (stage dispatch). Power quality at the
connection is checked for data-centre loads only: do it when
data_centre_load in `get_study_chain` is true or the user said there is
one, and otherwise say that it does not apply. To compare the plan under
three futures (a stress member, load growth and fuel price for each), point
the user to the Three futures line on the Improve card. The bundle runs in
the app, not through chat.

Stage 6 of the site study: dispatch.

The step is checked by the gate rules its completion criterion names. Done means the stage's record is current: it ran (or, for dynamics only, was skipped with its reason) and no input it read has changed since.

The site's load, the reliability goal and the grid frequency are the user's in every stage: never change them, and never let a step's result move them.

A gap may be filled only from these sources; mark each filled value assumed and say where it came from. Never pick a number of your own:

- Fuel prices and operating data from a Library item the user picks, or from the user's own data.
- The template's defaults, each marked assumed.

Never change:

- The planned capacities: dispatch runs the mix planning chose.
- The load, the goal and any clean-energy target the user set.

Hands on: Dispatch per operating mode (normal and emergency), the contingency verdicts, and the lifecycle cost and availability they give.

## Step: dynamics

"Checks in PSS/E and PSCAD." These run outside the app. The campus study
(`campus_get_study`) writes the PSS/E, PowerFactory and EMT cases; when
there is none yet, offer `campus_run_study` (a card follows). Point the user to the campus electrical page
to download them and to upload the EMT result files, and say the verdict
from `campus_get_emt_judgment`. When the user does not run them now, the stage
is skipped with that reason and shown as not run yet; never estimate a
verdict. Check the stage with `study_chain_gate` (stage dynamics).

Stage 7 of the site study: dynamics, run outside the app.

The step is checked by the gate rules its completion criterion names. Done means the stage's record is current: it ran (or, for dynamics only, was skipped with its reason) and no input it read has changed since.

The site's load, the reliability goal and the grid frequency are the user's in every stage: never change them, and never let a step's result move them.

A gap may be filled only from these sources; mark each filled value assumed and say where it came from. Never pick a number of your own:

- Only the result files the user uploads from the external tool; a verdict is read from them, never estimated.

Never change:

- The verdict of an uploaded case: a failed case with no mapped lever stays unresolved and is never passed.
- The load, the goal and the frequency.

Hands on: The judged cases and the constraints they hand back to planning. When the user skips the stage, the record carries the reason and the report says the dynamic checks were not run yet.

## Step: report

"Your report." Generate it on request (a card follows) and list what it
cannot claim: skipped stages, out-of-date stages and assumed values that
move the result. Check the stage with `study_chain_gate` (stage report).

Stage 8 of the site study: the report.

The step is checked by the gate rules its completion criterion names. Done means the stage's record is current: it ran (or, for dynamics only, was skipped with its reason) and no input it read has changed since.

The site's load, the reliability goal and the grid frequency are the user's in every stage: never change them, and never let a step's result move them.

A gap may be filled only from these sources; mark each filled value assumed and say where it came from. Never pick a number of your own:

- Only the stage records above; the report adds no number of its own.

Never change:

- A stage's result, status or assumed mark: the report states them as recorded, out-of-date and skipped stages included.

Hands on: The PDF, with the list of what it cannot claim (skipped stages, assumed values that move the result).
