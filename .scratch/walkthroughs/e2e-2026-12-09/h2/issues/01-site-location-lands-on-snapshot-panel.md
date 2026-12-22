# H2 hub walk 01: site location lands on snapshot panel

Status: done
Recheck 2026-12-22 (f11b1555): fixed: the link opens a "Site coordinates" drawer with only the form.
Severity: minor
Area: h2 (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

Guided Project & site: the template cannot run until a site location is set. 'Open here' opens the Expert Model Horizon panel titled 'Snapshot range & weightings' whose breadcrumb says 'Bus › Longitude'. The latitude/longitude form sits below three stat cards, under a '3D site' heading with a 'Create 3D site' button that is not needed to clear the check.

## Why it matters

A user following the hint sees a snapshot settings page, not a location form. Confirming the coordinates already clears the blocker, so 'Create 3D site' reads as a required next step.

## Suggested fix

The form is already scrolled into view (openSiteAnchor requests it). Only the drawer title and the optional 3D site button mislead. Site 3D rule 4 makes the Model Horizon panel the home of the coordinates, so the title is a design call: retitle the drawer 'Site location' when opened from the site link; say that confirming coordinates is enough and that 3D site is optional. Files: pages/ModelHorizon.tsx, SiteSetupSection. UX review needed.
