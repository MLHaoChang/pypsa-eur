<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 26b Contingency inputs: unreadable island sidecar and a stray group key

Status: needs-triage
Review: GK A
Blocked by: 26 (PR2 #2984)
Size: S
Source: GK A (63) non-blocking notes on #2984 (DC 26 PR2)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

From #2984, in `services/solver/contingency_dispatch.py`:

1. `project_inputs` maps a `ContractError` from `load_island_config` to the named `ContingencyDispatchError`, but an `OSError` on the read (permissions, a directory in the file's place) escapes raw. The docstring promises "a sidecar that cannot be read is refused by name".
2. `_check_raw` admits a `group` key on every entry kind; `scenarios_from_entries` and `resolve` read it only for `common_cause`. A `group` on a `grid_loss` or `unit_trip` entry is ignored without a word.

## Acceptance

- An `OSError` on the island sidecar (and on the RAM groups read, if it can raise one) is refused as `ContingencyDispatchError` naming the file, never raw (test that injects the fault after the fixture is built, GK A (19))
- A `group` key on a non-`common_cause` entry is refused by name on every entry point (config and `scenarios_from_entries`), per GK A (63) 1 (test; mutant dropping the check is killed)
