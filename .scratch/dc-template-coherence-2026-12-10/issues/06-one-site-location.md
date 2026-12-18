<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# One site location feeds buses, time zone and ambient

Status: done
Type: bug
Model: Sonnet. Review: GK B + UX.
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` stalls S4, S6. Shots: `../shots/dc-02-guided-project-site-light.small.png`, `../shots/dc-03-guided-site-coords-light.small.png`.

## Problem

- The create form says latitude and longitude are "Needed before the first run" but does not require them, so the project opens blocked.
- §1's blocker "The site has no location … (Project & site › Bus › Longitude)" links "Open here ›" to a drawer that covers the fix, which is the "3D site › Site coordinates" field.
- After "Confirm coordinates" the blocker clears, but the Expert bus table still reads 0/0 for every bus, Issues › Topology still lists "Bus has no location" ×3, and "Site time zone" stays UTC.

## Acceptance criteria

- [x] One site location, set in the create form or §1, fills the bus coordinates that are unset, the site time zone and the ambient derivation.
- [x] The §1 blocker's link opens the field that clears it, not over it.
- [x] The Topology check and the blocker agree after the location is set.
- [x] The blocker names the input ("Site location"), not a bus field path.
- [x] Test: set location → buses, time zone and ambient updated; shots of §1 before and after.

## Likely files

`frontend/src/pages/hubDesign/cards/StartCard.tsx`, `frontend/src/pages/hubDesign/cards/DcLoadForm.tsx`, `backend/services/flow_service.py`, the 3D-site coordinate route, `backend/services/dc_load_update.py` (`site_latitude`).

## Comments

- Status sweep 2026-12-12: Partial: location in create form and Run gating landed (#1802, #2082). Left: bus coordinates and time zone from the location, Topology agreement.
- 2026-12-14 (DC COH 06): confirming the anchor now places the unset buses and re-derives the ambient (`services/site_location_apply.py`); the blocker names "Site location" and opens the site_anchor field. Gaps: the **site time zone** is not derived (no coordinate-to-zone lookup in the repo; owner decision pending), and a project that is not open gets its anchor only (`buses: "not_loaded"`).

- 2026-12-15 (DC COH 06 time zone, TZ-DEP-1): confirming derives the IANA zone with `timezonefinder` (`services/site_timezone.py`), stored as `anchor.timezone` (derived default; `commercial.timezone` set by the user is kept, outcome `timezone: set|unchanged|kept|failed`). Shown in §1. It does not change `commercial.timezone` or the load series. Shots: `.scratch/dc-template-coherence-2026-12-10/shots/06-timezone/` (Guided and Expert, before/after, and a failed-part note through a stubbed response). The real-lookup test runs with the package installed.
