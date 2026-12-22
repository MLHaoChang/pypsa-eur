# Escape closes the hub page behind an open drawer and leaves the drawer open

Status: needs-triage
Severity: minor
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

Step 1, "Open here ›", confirm the coordinates, press Escape: the Hub design panel closes, the drawer stays (`App.tsx:592`). For Project setup.

## Suggested fix

Close the top drawer first.
