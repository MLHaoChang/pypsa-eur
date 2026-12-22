<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off > Specialist packet says there are no PSS/E bundles when there are

Status: ready-for-agent
Severity: medium
Area: E2E 1, data centre, Guided (2026-12-22)

## What happened

After grid checks, `GET /api/campus-electrical/{name}/psse` lists bundles (.raw, .dyr, .con, EMT sheets) and `/powerfactory` lists .dgs bundles. The tab says "A project with a campus Grid study will hand over its PSS/E bundles here once that export lands. This project has neither yet."

## Cause

`SpecialistPacketTab.tsx` reads only the planning-to-dynamics study.

## Suggested fix

Show or link the existing campus case downloads (`components/downloads/CampusCaseDownloads.tsx`). Whether they are reachable elsewhere in Guided was not checked.
