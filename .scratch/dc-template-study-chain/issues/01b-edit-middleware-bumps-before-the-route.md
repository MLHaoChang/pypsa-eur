<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01b Edit middleware moves the fingerprint stamp before the route runs

Status: needs-triage
Model: claude-opus-5-5
Model tier: opus
Review: GK A + GK B
Blocked by: 01
Size: S
Wave: W0
Source: GK B review of PR #2306 (READ-EPOCH-1 residual)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

The study-chain probe (`services.study_chain.network_probe`) hashes the network without a lock. It keeps a hash only when no write was in flight before or after it and the provenance cache stamp did not move. A REST edit under `_UNDO_PREFIXES` moves that stamp only after its response (`bump_revision` / `_bump_request_inputs` in `main.py`). So an edit that takes and releases the mutation lock entirely inside one hash, read before its bump lands, can be cached for the old stamp until the bump. Only the Guided flow's display can show it, briefly: a stage's pin hashes afresh under the lock.

Close it: the edit middleware moves the inputs stamp (`dirty_state.bump_inputs`) for a write under the undo prefixes before `call_next`, as well as after.

## Acceptance

- A REST edit that runs entirely inside a probe's hash moves the stamp before it touches the network, so that hash is not kept (test).
- Existing PG-04a / P33b counters keep their contracts: the edit counter (`network_revision`) is unchanged; only `input_generation` moves early.
- The probe's docstring drops the residual note.

## Files

- `pypsa-gui/backend/main.py` (undo-prefix middleware)
- `pypsa-gui/backend/services/study_chain/__init__.py` (docstring)
- a test beside `tests/test_study_chain_routes.py`

## Comments
