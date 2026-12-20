<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 26b Contingency inputs: a stray group key is ignored

Status: needs-triage
Review: GK A
Size: S
Source: GK A (63) non-blocking note on #2984 (DC 26 PR2)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

In `services/solver/contingency_dispatch.py` (from #2984): `_check_raw` admits a `group` key on every entry kind; `scenarios_from_entries` and `resolve` read it only for `common_cause`. A `group` on a `grid_loss` or `unit_trip` entry is ignored without a word (`test_entry_defaults_and_odd_entries` pins that today).

(The unreadable island sidecar and the unhashable outaged entries noted on #2984 were fixed in that PR: the named sidecar refusal, and the shared `_is_pair` check.)

## Acceptance

- A `group` key on a non-`common_cause` entry is refused by name on every entry point (config and `scenarios_from_entries`), per GK A (63) 1 (test; mutant dropping the check is killed)
