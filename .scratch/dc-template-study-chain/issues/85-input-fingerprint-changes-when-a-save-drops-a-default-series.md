<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 85 A saved project's input fingerprint changes when an input series holds its default in every hour

Status: needs-triage
Review: GK B
Blocked by: none
Size: S
Source: DC 50 PR-2 (W5), 2026-12-22

## Problem

PyPSA's export leaves out a series that equals its attribute's default in every hour. The input fingerprint (`services/workflow_tools.py`, `_walk_digests`) hashes the input series the network holds, so a network with such a series has another fingerprint after it is saved and opened again. Every study-chain record pinned before the save then reads out of date although no input changed, and the EMT packs do not cite it.

## Evidence

- Measured on the campus test network with `marginal_cost` 0, `p_max_pu` 1 and `q_set` 0 on one component each: the live digest is not among the reloaded network's digests, under any vouching recipe.
- `study_chain.chain_state` on the reloaded network gives the same answer, out of date, so the study chain shows it too. It is no fault of the EMT packs' reader.
- `test_emt_playback_service.py::test_a_record_whose_input_series_the_save_drops_is_named_never_cited` pins today's answer.
- The templates `eh_datacenter` and `eh_datacenter_staged`, as built, hold no such series and keep their digest.
- Related, for outputs: `.scratch/dispatch-digest-save-roundtrip/issues/01-dispatch-digest-differs-after-save.md`.

## Proposed fix

A new input recipe that leaves an all-default series out and narrows the one before it, so records pinned under the older recipes keep matching (FP-OLD-1). Digests already recorded in projects must keep matching. Plan to GK B first.

## Acceptance criteria

- [ ] The three cases above keep a matching fingerprint through a save and a reload.
- [ ] A record pinned under each older recipe still matches.
- [ ] A series that differs from its default in one hour still changes the fingerprint.
