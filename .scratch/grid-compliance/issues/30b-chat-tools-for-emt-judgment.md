<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Chat tools for the EMT pack judgment

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: GK B
Blocked by: none
Size: S
Type: task
Source: GC-30 (the GUI now calls these two routes)

## What is left

The assistant can read and re-run the pack judgment the GC-30 panel shows. Until a tool serves them, the route-parity check holds these two routes here:

- `GET /api/campus-electrical/{name}/judgment`
- `POST /api/campus-electrical/{name}/psse/{bundle}/emt/judge`

The upload route (`POST .../emt/results`) is a `binary-transfer` limitation.
