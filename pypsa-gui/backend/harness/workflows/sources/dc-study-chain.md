---
id: dc-study-chain
title: Full site study in eight stages
intent: Study a site from its inputs to the report in eight stages, each checked before the next.
when: [guided, expert]
order: 6
needs_project: true
opening_request: Walk me through the full study of this site, stage by stage, starting with what we know and what we assumed.
steps:
  - id: inputs
    title: Inputs and assumptions
    done_when: The user has seen what is known and what is assumed, each gap is filled from a listed source or accepted as assumed, and the candidates are picked.
    chain_stage: inputs
  - id: load
    title: Load and load-side BESS
    done_when: The user has seen the raw and the smoothed load and the battery requirement it sets.
    chain_stage: load
  - id: time-base
    title: Time base
    done_when: The user has seen how the year is represented, its fidelity score and the stress cases.
    chain_stage: time_base
  - id: reliability
    title: Reliability (RAM)
    done_when: The user has heard the availability against the target and each single point of failure in a sentence.
    chain_stage: ram
  - id: plan
    title: Capacity planning
    done_when: The user has compared the mixes and the chosen mix is recorded.
    chain_stage: planning
  - id: operate
    title: Resilient dispatch
    done_when: The user has seen the normal and the bad day and each contingency's verdict.
    chain_stage: dispatch
  - id: dynamics
    title: Dynamics
    done_when: The external checks are downloaded, uploaded and judged, or the user skipped them and the record says not run yet.
    chain_stage: dynamics
  - id: report
    title: Report
    done_when: The PDF is generated and the user has heard what it cannot claim.
    chain_stage: report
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

## Step: load

"How the load moves." Read the load with `get_aggregate_load` and show the
raw against the smoothed series for one window, then the battery
requirement rows (power, energy, ramp, cycles, state-of-charge band). The
smoothing is the battery's job: the load itself stays as the user gave it.
Check the stage with `study_chain_gate` (stage load).
When it reads "Does not apply", say so with its reason and go on; never call it done.

## Step: time-base

"How the year is represented." Say how many days stand for the year, the
fidelity score against the full year, and the stress cases with
`get_stress_scenarios`. Check the stage with `study_chain_gate` (stage
time_base).

## Step: reliability

"Where it can fail." Say the availability against the target, then each
single point of failure in one sentence; `get_fmeca` reads the FMECA
worksheet (single points of failure and criticality), `get_fmea_worksheet`
holds the failure modes, and `run_fmea_sweep` runs the outage sweep on request
(a card follows). Check the stage with `study_chain_gate` (stage ram).

## Step: plan

"Which mix." Compare the mixes (at least three when the stage offers
them) on cost and availability, and say which one is chosen and why. The
constraints reliability handed on hold. Check the stage with
`study_chain_gate` (stage planning).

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

## Step: dynamics

"Checks in PSS/E and PSCAD." These run outside the app. The campus study
(`campus_get_study`) writes the PSS/E, PowerFactory and EMT cases; when
there is none yet, offer `campus_run_study` (a card follows). Point the user to the campus electrical page
to download them and to upload the EMT result files, and say the verdict
from `campus_get_emt_judgment`. When the user does not run them now, the stage
is skipped with that reason and shown as not run yet; never estimate a
verdict. Check the stage with `study_chain_gate` (stage dynamics).

## Step: report

"Your report." Generate it on request (a card follows) and list what it
cannot claim: skipped stages, out-of-date stages and assumed values that
move the result. Check the stage with `study_chain_gate` (stage report).
