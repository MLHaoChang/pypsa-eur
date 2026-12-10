# Chat cannot read or set the project's grid code

Status: needs-triage
Severity: minor
Area: grid (follow-up to GRID-04, #2479 / #2491 / S2)

## What is missing

GRID-04 made the grid code a project setting, read and written by:

- GET /api/campus-electrical/{name}/grid-code-setting
- PUT /api/campus-electrical/{name}/grid-code-setting

The Guided Connection step and Expert "Grid code and PCC" have a "Grid code" select for it. Chat has no tool for it: `services/not_via_chat.d/claude-grid04-grid-code-setting.json` says so ("unbuilt") and points to the select. Until a tool exists, route parity holds both routes as `held-by-spec` on this issue.

## Done when

A chat tool reads the setting (id, title, where it came from, whether the TRGC chain is in force) and one sets it, through the same service as the routes. The not-via-chat entry and the held-by-spec limitations go.
