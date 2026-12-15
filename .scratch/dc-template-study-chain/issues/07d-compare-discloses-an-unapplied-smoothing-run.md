<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 07d Compare says when a stored smoothing run was not applied

Status: needs-triage
Model tier: opus
Review: GK A
Blocked by: 07c
Size: S
Source: GK A (55) non-blocking note on the 07c plan, 2026-12-15
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

The intent comparison (`routers/compare.py`, `project_floors`) judges the smoothing run with `inputs["ramp_mw_per_min"]`. A request body can override that ramp. The load card uses the server-resolved connection ramp (`grid_readiness.connection_ramp`). With an override the run reads stale, and compare falls back to the closed-form floors. That fails closed, but it does so silently. Decide whether compare should report that a stored smoothing run exists and was not applied, and why (ramp override, stale inputs).

## Acceptance

- Either compare's result names an unapplied run and the reason, or this ticket records why it should not.
