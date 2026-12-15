<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# `changed_before_error` phrase says "after changing the network" for non-network stores

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: GK B
Blocked by: none
Size: S
Type: task
Source: GK B (97) review ask on AA 43 (issue 43)

## What is wrong

The read-back adapters for the Library, uploads, plans, tasks, experiments, campaigns and grid-compliance tracker report `uncertain` with the reason `changed_before_error` when a call raised after it changed its own store. The frontend phrase for that reason says "after changing the network". For these tools nothing in the network changed, so the sentence is wrong for the person reading it.

## What to do

- Find where the frontend maps `changed_before_error` to its phrase (grep the reason in `pypsa-gui/frontend/src`).
- Make the phrase neutral ("after changing something") or choose it by the tool's store family, with a test that a Library, upload and plan tool no longer read "network".
- The reason string itself stays; the error-kind manifest does not change.
