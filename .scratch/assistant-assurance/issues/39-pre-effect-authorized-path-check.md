<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Pre-effect authorized-path check for ordinary writes

Status: ready-for-agent
Model: Opus
Review: GK B (plan first: the staging design per family)
Blocked by: none
Size: L
Type: task
Source: issue 11 S1 (GK B (77) ruling on the A3.5 clause, 2026-12-01)

## What is left

Reliability contract §4 asks admission to enforce "authorized effect bounds"; test-plan A3.5 lists "unauthorized changed paths ... block before effects". On master this holds before the effect only for a read_only restriction and the strict `update_component` contract (`harness/effects.py`). For ordinary write tools, a handler that writes more than its arguments say is caught only after the write: `extra_edits` makes the outcome partial (`harness/outcomes.py`, `tests/assurance_acceptance/test_p3_raise_and_extra.py`).

GK B (77): a check derived from the confirmed arguments cannot fail, because the confirmation already binds them. The overreach is a handler writing beyond its arguments. Design question: how can it be stopped before commit, for example by writing to a staged copy whose changed paths are compared against the authorized set before commit, per family?

Issue 11 stays open on this clause until this lands or the coordinator splits it off.
