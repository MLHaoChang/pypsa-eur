<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 26b Contingency inputs: unhashable outaged entries and a stray group key

Status: needs-triage
Review: GK A
Blocked by: 26 (PR2 #2984)
Size: S
Source: GK A (63) non-blocking notes on #2984 (DC 26 PR2); item 1 from GK A (64) on #2984 @b64a0860
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

In `services/solver/contingency_dispatch.py`:

1. On master since PR1: `issues()` takes `Scenario` objects directly, and a pair whose element is unhashable, such as `(["Link"], "import")` or `({"a": 1}, "x")`, makes it raise `TypeError: unhashable type` at the set build (line 186 at #2984 @b64a0860) instead of the named "is not a (component, name) pair" refusal. `stage2_variables` raises the same way. Whether the config path (`_check_raw`) can reach it is not checked.
2. From #2984: `_check_raw` admits a `group` key on every entry kind; `scenarios_from_entries` and `resolve` read it only for `common_cause`. A `group` on a `grid_loss` or `unit_trip` entry is ignored without a word (`test_entry_defaults_and_odd_entries` pins that today).

(The unreadable island sidecar noted on #2984 was fixed in that PR at b64a0860.)

## Acceptance

- An outaged entry whose component or name is not a string is refused by name in `issues()`, and `stage2_variables` skips it, never a TypeError (test with a list and a dict element through a `Scenario`)
- A `group` key on a non-`common_cause` entry is refused by name on every entry point (config and `scenarios_from_entries`), per GK A (63) 1 (test; mutant dropping the check is killed)
