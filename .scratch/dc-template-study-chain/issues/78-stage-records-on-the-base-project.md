<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 78 Nothing writes a study-chain stage record on the base project, so the Guided steps cannot complete

Status: needs-triage; partly done (#3363, #3428), checked 2026-12-30; left: Only the first study step can be marked done on a project itself; reliability, load, time base, planning, dispatch, dynamics, report and naming the connection bus are left.
Review: GK A + GK B
Blocked by: none for the design; bundle_chain.py edits after 21
Size: L
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

Every step of the Guided `dc-study-chain` workflow needs its stage record to read done. On the base project nothing writes one. The runners exist for three of the eight stages (inputs, ram, planning) and write on scenario forks only; planning feedback is the other writer and no route starts it. Issue 38c names this as its blocker, but no issue carried the work.

## Evidence

- pypsa-gui/backend/services/run_profiles.py:865-890 gates each stage on `chain.<stage>.status == done`
- pypsa-gui/backend/services/study_chain/bundle_chain.py:469-473 `STAGE_RUNNERS` holds inputs, ram, planning
- pypsa-gui/backend/services/study_chain/feedback_store.py:278 is the only other `record_stage` caller
- Found by reading; not reproduced in the app.

## User impact

The data-centre study cannot be completed step by step on an ordinary project.

## Proposed fix

Design first: which existing study writes which stage record on the base project, and which stages need a runner. Then one slice per stage. 06d and 07b belong inside it.

## Acceptance criteria

- [ ] On a data-centre project, running a stage's study marks that stage done, and an upstream edit marks it out of date.
- [ ] The first Guided gate passes on the base project in a test through the real route.
- [ ] A stage with no runner says so in words.
- [ ] The study basis names the bus of the connection for every template, read from the network: only when exactly one active connection is marked and its bus is clear, on the same side as in the two data-centre templates; several or none stay empty. A stored basis is byte-identical before and after, and a stage record made before stays readable.

## Since G3 (the study is offered on every project)

The app now says which stages it cannot mark as done and why (`services/study_chain/marking.py`, read from the writers). A new writer changes that by itself; one outside `bundle_chain.STAGE_RUNNERS` and `feedback_store` must be named in `marking.writers`, and a test asks for it.

## Decided 24 Dec 2026 (planning lead, coordinator, gatekeeper of the app)

- One PR per stage, in this order: inputs, reliability, load, time base, planning, dispatch, dynamics, report. The connection's bus is a small PR of its own.
- A stage is done only through a finished, stored result that matches its inputs now. The same holds for every template and for an own network.
- Reliability pins the unit sizes it studied, with the rounding of an existing fingerprint, and is out of date when they differ from the plan. Planning pins the firm floor it was built with, not the reliability record: only a higher floor makes it out of date, beside its own inputs (project data, prices, time base).
- A missing, stopped or out-of-date reliability result asks planning for nothing. Planning then says that no floor from reliability was used, and the chain does not read as finished.
- A firm floor that counts any machine at its good case, for want of a bad one, is not established: planning may not use it (gatekeeper of reliability, 28 Dec 2026). The reliability record names such a machine.
- "Does not apply" is worked out on every read, with its reason, and never stored. "Can't tell" keeps the stage open.

### 1. Inputs

The user's own optimisation (`services/study_chain/run_record.py`) marks it, in the solve queue and in the direct run: full, rolling, year by year and with fixed sizes. A run that the assistant or Guided starts solves a captured copy; it marks the stage once its result has become the project's. A load flow alone, the solves inside a study and a "Three futures" copy do not. The assumption rows are read at the start of the run, under the lock on its network.

### 3. Load

- A site without a data-centre load: "Does not apply" (`record.evaluate`, `applies`).
- Otherwise generating the load profile marks it (`services/study_chain/load_record.py`). The record names the run and pins nothing of the network; every read compares the run's own fingerprint, from its manifests. Whether the battery is large enough, and what the torsional limits say, is worked out on every read.
- A project without the data-centre set-up (`dc_load.spec`) cannot generate a profile, so the app cannot mark the step there. Opening the run for own networks is a PR of its own.

### 3a. Which battery the profile is made for (open, a PR of its own)

Today it is the first load-side battery of the network (`load_smoothing_view.run_unit`): on the data-centre template the UPS battery, not the smoothing battery. Rule (gatekeeper of reliability, 28 Dec 2026): the battery marked for smoothing (`smoothing_tier`) first; a UPS battery only when none is marked, or when the marked one has no size after the optimisation. Until then the step names the battery it judged and says, for one that also bridges an outage, that this is not checked.
