<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Fork follow-ups: nested `run` dirs ignored, dispatch-source clear unchecked, no UI hint

Status: needs-triage; partly done, checked 2026-12-30; left: A copy of a project still leaves out any inner folder named 'run', and the screen does not say where the copy takes its dispatch from.
Review: GK A
Size: S
Source: project-io backlog (coordinator)
Confidentiality: SAGC-1. Generic engineering only.

## What

- `forks._copy_walk` uses `ignore_patterns("run")`, which also drops any nested directory named `run`, not only the top-level one.
- The bundle-fork path clears the dispatch source with no check that it was cleared.
- The UI gives no hint of a fork's dispatch source.

## Where

`forks._copy_walk` (`grep -rn _copy_walk pypsa-gui/backend`).

## Why it matters

A nested `run` folder silently missing from a fork loses user data.
