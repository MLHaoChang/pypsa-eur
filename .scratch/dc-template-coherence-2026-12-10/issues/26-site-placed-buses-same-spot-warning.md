<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 26 Buses the site location placed together are flagged "Two buses at the same spot"

Status: needs-triage
Review: UX
Size: S
Source: UX (49) follow-up from the review of #2715 (DC COH 06)

## What

Confirming the site location (§1, or the create form) puts every never-placed bus at the site's coordinates. Topology then raises one advisory "Two buses at the same spot … one bus placed twice, or two that should share a site?" per pair (three for a three-bus DC site), about a placement the app made on purpose. The user did nothing wrong and has nothing to fix.

## Acceptance

- Buses placed at the confirmed site anchor (by the site location, not by hand) are not flagged by the same-spot check; a bus a user puts on top of another still is.
- A test for both cases and an Expert shot of Topology after confirming.
