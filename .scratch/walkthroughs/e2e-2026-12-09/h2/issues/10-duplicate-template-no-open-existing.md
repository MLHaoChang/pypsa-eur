# H2 hub walk 10: duplicate template no open existing

Status: ready-for-agent
Severity: polish
Area: h2 (WALK-E2E-1, WALK-FIX-1: fix-small)

## What was seen

Creating 'Industrial Hydrogen Hub' a second time shows 'A project named Industrial Hydrogen Hub already exists, so nothing was created.' with no action.

## Why it matters

The user must close the dialog and find the project. Network log shows the 409.

## Suggested fix

Add an 'Open existing' action to the message (the project id is known from the list) or offer a numbered name.
