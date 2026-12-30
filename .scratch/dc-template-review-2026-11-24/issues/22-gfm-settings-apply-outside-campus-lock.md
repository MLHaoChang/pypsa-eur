<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 22 (DC 12 follow-up) The GFM-settings apply writes the island sidecar outside the campus lock

Status: needs-triage; partly done (#3167), checked 2026-12-30; left: Both applies now take the same lock, but no test runs the two against each other.
Model: claude-opus-5-5
Review: GK B
Blocked by: none
Size: S
Source: DC 12b-3, GK B (96) review of #2685 (issue 12 ## Comments)
Severity: minor

## Problem

The control-strategy apply (`services/control_strategy.apply`, its route and its chat path) holds
`cst.apply_lock(project)` from the card check to the write of the island sidecar and the campus file.
The GFM-settings apply (`campus_island_tuning.apply_settings`, the island GFM route and its chat path)
writes the same sidecar through `cit.write_island_files` without that lock or `ce._lock`. So the
control-strategy apply's lock does not exclude it: a GFM-settings apply landing between the
control-strategy apply's check and its write can be overwritten, or overwrite it, with no 409.

## Acceptance criteria

- [ ] Every writer of the island sidecar and the campus file's GFM settings takes the same per-project
      lock across its check and its write.
- [ ] A test interleaves the two applies (one held inside its lock) and shows the second waits or is
      refused, with nothing lost.
