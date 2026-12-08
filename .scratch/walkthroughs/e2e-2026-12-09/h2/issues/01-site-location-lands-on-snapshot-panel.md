# H2 hub walk 01: site location lands on snapshot panel

Status: ready-for-agent
Severity: major
Area: h2 (WALK-E2E-1, WALK-FIX-1: fix-small)

## What was seen

Guided Project & site: the template cannot run until a site location is set. 'Open here' opens the Expert Model Horizon panel titled 'Snapshot range & weightings' whose breadcrumb says 'Bus › Longitude'. The latitude/longitude form sits below three stat cards, under a '3D site' heading with a 'Create 3D site' button that is not needed to clear the check.

## Why it matters

A user following the hint sees a snapshot settings page, not a location form. Confirming the coordinates already clears the blocker, so 'Create 3D site' reads as a required next step.

## Suggested fix

Open the panel scrolled to, and focused on, the site-location form; title it 'Site location'; say that confirming coordinates is enough and that 3D site is optional. Files: pages/ModelHorizon.tsx, SiteSetupSection. UX review needed.
