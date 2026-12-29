# 'Open here' on the 'site has no location' blocker opens a drawer titled 'Snapshot range & weightings'

Status: done (rechecked 2026-12-22: the drawer is titled 'Project & site › Site coordinates')
Severity: minor
Area: microgrid (e2e walkthrough 2026-12-09)

## What I saw

Step 1 (Guided). The blocker says 'Project & site > Bus > Longitude'. Open here shows a drawer headed 'Project & site / Bus / Longitude' whose first card is 'Snapshot range & weightings' (168 snapshots, hourly). The latitude/longitude fields sit lower in a '3D site' box beside a 'Create 3D site' button and 'Not set'. Entering -8.65 / 115.2 and Confirm coordinates did clear the blocker.

## Why it matters

The drawer's title and first card do not match the thing the user was sent to fix, so the lat/long box is easy to miss.

## Suggested fix

Fix small: when the drawer is opened for the location blocker, put the coordinates box first and title the drawer 'Site location'.
