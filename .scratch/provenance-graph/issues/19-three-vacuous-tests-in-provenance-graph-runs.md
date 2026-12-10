<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Three provenance-graph run tests pass with their stub removed

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: GK B
Size: S
Source: GK B (88) on #2517
Confidentiality: SAGC-1. Generic engineering only.

## What

On master these pass even with the stub they guard removed, so they check nothing:
- `test_a_recorded_none_against_a_current_none_is_never_fresh`
- `test_a_brief_never_reads_none_against_none_as_current`
- `test_an_empty_recorded_fingerprint_is_no_record`

## Where

`pypsa-gui/backend/tests/test_provenance_graph_runs.py`.

## Why it matters

Done when each test fails with the guarded behaviour removed (mutate, see it red, restore).
