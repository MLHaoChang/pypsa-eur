<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 84 The reliability step stays "up to date" after a failure rate or repair time is edited

Status: needs-triage
Review: GK A
Blocked by: none
Size: S
Source: integrated design P0, PR 1b (22 December 2026)

## Problem

The reliability step (`ram`) of the study chain works out its firm-capacity floor from failure rates and repair times. Its record pins the network fingerprint, and that fingerprint leaves these columns out. After an edit of a rate, the step and the planning step after it still read "fresh".

## Evidence

- `pypsa-gui/backend/services/study_chain/bundle_chain.py` `_run_ram`: `_record` pins `network_fingerprint` and the ledger rows, nothing about outage data. The reliability diagram (`services/adequacy/rbd.py`) reads the rates.
- `tests/test_integrated_design_inputs.py::test_the_network_fingerprint_does_not_move_with_a_failure_rate`: the fingerprint is the same before and after setting `outage_rate_value` and `mttr_hours`.
- Not run: an edit in a project with a stored `ram` record, through the app.

## Possible fix

`services/integrated_design/inputs.py` `outage_inputs` gives a digest of these columns, and a record can pin it (`inputs.pins`). Today only a step of the integrated design may. A record stored without the pin has to read "unknown", not "fresh", or every stored study changes state: a decision for GK A.
