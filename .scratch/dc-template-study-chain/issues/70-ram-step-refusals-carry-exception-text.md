<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 70 RAM step refusals carry raw exception text

Status: needs-triage
Review: UX
Size: S
Source: UX (48) follow-up from the review of #2690 (DC chain 17), relayed by the coordinator

## What

`services/study_chain/bundle_chain.py` raises `StepRefused(f"the RAM exchange cannot be built: {exc}")` (about line 215) and `StepRefused(f"the RAM firm floor cannot be held: {exc}")` (about line 298). The refusal reaches the user, so the raw `ValueError` / `RamExchangeError` text lands in it, with a chained colon, against review-ux.md rules (bd) and (bi).

## Acceptance

- Each refusal is one full sentence from a word map keyed by the error kind; the exception text goes to the log only.
- A test per refusal pins the sentence and shows no exception text in it.
