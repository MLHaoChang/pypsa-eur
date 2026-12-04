<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 07b Stage 3 reads the smoothed PoC series

Status: needs-triage
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 07, #2361 (DC 31 A2), DC 46
Size: S
Wave: W2
Source: split from 07 (GK A plan ruling Q2 (a), 2026-12-04)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

The study chain's `time_base` stage (stage 3) takes the hourly PoC load from the 07 smoothing run (`load_smoothing.hourly_schedule`: `poc_mw = load − s`) when a current run exists, and the hourly load otherwise, and records which in its stage record. 07 does not touch `services/study_chain/` or `bundle_run.py`, which #2361 and DC 46 have open.

## Acceptance

- A current 07 run gives stage 3 the PoC series; a stale or missing one gives the hourly load, and the record says which (test)
- The stage record's input digest includes the 07 run digest
