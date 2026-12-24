<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 78 Nothing writes a study-chain stage record on the base project, so the Guided steps cannot complete

Status: needs-triage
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
