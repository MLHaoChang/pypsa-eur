# Guided Connection shows a generation-only plant's 20 MW import limit, never its 70 MW export limit

Status: needs-triage
Severity: minor
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

Section 3 reads "Connection limit: 20 MW" and "Connection point: Grid import (20 MW)". The 70 MW export link is what limits this plant. It also asks for a critical load ("Must stay on: none tagged") on a site with no load.

## Suggested fix

Name both directions; drop the critical-load line when the site has no load.
