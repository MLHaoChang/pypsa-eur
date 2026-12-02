<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 — Light-theme screenshots of a solved project (THEME-LIGHT (d) follow-up)

Status: needs-info
Type: task
Review: UX 37
Source: owner decision TL-SHOTS-12 (2026-12-01): #2195 merges with its 12 home/admin shots; the solved-project shots move here.

## What is left

UX 37's condition 3 for THEME-LIGHT (d) asked for light and dark shots of the pages that need a solved project:

- Compare
- Time series
- Load profile
- Cost build-up
- The toast
- The crashed panel
- The satellite legend
- The basemap

## Why it was not done in #2195

The shot harness (`node scripts/ui-cohesion-shots.mjs .scratch-shots-d eh_datacenter`, run from `pypsa-gui/frontend`) creates a dev project from the `eh_datacenter` template and runs one solve on the local API. In auto mode, the classifier refused it with [Undermining Oversight], even with the PERM-SHOTS-1 allow rule in `.claude/settings.json`.

## Done when

The eight screens above are shot in light and dark, committed under `.scratch/theme-light/shots-d/`, and reviewed by UX. Any colour fixes they show are landed. The session needs either a permission mode other than auto (the owner approves the one call) or a shot route the classifier accepts.

## Comments

Triage 2026-12-01: the shot harness run was refused by the auto-mode classifier; needs an owner allow-rule or a manual run.
