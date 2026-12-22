<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 35 One way to find and judge the project behind a reused dispatch

Status: ready-for-agent
Size: M
Review: GK GridSpine, Security
Source: ruling on the merge of issues 01 and 10, 2026-12-22
Evidence: CONFIRMED by the gatekeeper on the merged code
Related: 01, 10

## What

The app finds the project behind a reused dispatch in two ways:

- **Run gate, issue 01:** the network named in `solve_check.json` of the reused run (`_project_network`).
- **Status and note, issue 10:** the `config.json` files of the studies in the chain (`_project_file_behind`).

Neither can simply go. Runs from before issue 01 have no check file, and `config.json` says what the source study reads now, not what its run read.

## Fix and acceptance

Use the network named in the reused run's `solve_check.json` first, through `_project_network`, which only compares the path with the organization's projects and never opens the text. Follow the `config.json` files only when there is no check file.

- [ ] A project saved again with the same solve: no "changed" note, and the study is not stale because of it
- [ ] A source study switched to another source while the project is unchanged: the status finds the project. Today it reads "unknown"
- [ ] A reuse of a reuse without a check file whose project changed: refused. Today it runs with a note
- [ ] The status is polled, so it does not load the network on each read

## Files

`pypsa-gui/backend/services/gridspine_service.py`, `pypsa-gui/backend/services/saved_solve.py`, `gridspine/drivers/freshness.py`, `gridspine/drivers/status.py`
