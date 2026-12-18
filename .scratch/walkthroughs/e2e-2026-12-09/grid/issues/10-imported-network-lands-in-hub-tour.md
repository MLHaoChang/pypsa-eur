# An imported PSS/E case opens in Guided Hub design with the hub tour

Status: needs-triage
Severity: minor
Area: grid (e2e walkthrough 2026-12-09)

## What I saw

After Create project the 14-bus IEEE case opens in Guided with 'Hub design', 'Design a hub, section by section' and the example site picker. The case is a transmission network, not a hub. (Cases beyond case14 and the grid study of an imported network were not walked.) For the Project setup walk.

## Why it matters

The first screen asks the user to choose a data-centre example for a network they just imported.

## Suggested fix

Open an imported network in Expert, or skip the tour and example picker when the project has buses and no template.
