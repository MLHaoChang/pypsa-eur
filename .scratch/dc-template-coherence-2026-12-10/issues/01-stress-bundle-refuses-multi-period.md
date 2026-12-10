<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Study chain and "Three futures" fail on the staged template

Status: ready-for-agent
Type: bug
Model: Opus. Review: GK A.
Size: M
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` verdict row 5, stall S20.

## Problem

On `eh_datacenter_staged`, Scenarios › "Three futures" (the only writer of study-chain stage records, `services/study_chain/bundle_chain.py:78,150,203`) fails 3 of 3 forks with "the fork stopped on an internal error". The backend raises `ValueError: the stress bundle needs a single-period network` (`services/adequacy/stress_bundle.py:211`). The staged template is multi-period, so its study chain can never start: `GET /study-chain` stays `started: false` with all eight stages `not_run` after the Guided study and after the futures run. The UI shows "internal error", not the cause.

## Acceptance criteria

- [ ] The stress bundle builds on a multi-period network: one representative set per investment period, or the bundle picks a named period. Which one is stated in the stage record.
- [ ] "Three futures" on a fresh `eh_datacenter_staged` project finishes with stage records written for the stages that have runners (`inputs`, `planning`).
- [ ] A refusal that remains reaches the UI as a sentence naming the cause and the next action, never "internal error" (UX (al), (am)).
- [ ] Test: a multi-period template fixture runs the bundle and writes a record; the single-period path is unchanged.

## Likely files

`services/adequacy/stress_bundle.py`, `services/study_chain/bundle_chain.py`, `services/time_base_fidelity.py`, `tests/test_eh_datacenter_staged_case.py`.

## Out of scope

Stage views (SC#36, SC#37); runners for the remaining stages.