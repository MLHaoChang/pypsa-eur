<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Guided hides the Control chapter when the proposal is refused; Expert shows the error

Status: needs-triage
Severity: minor
Area: E2E 1, data centre, Guided (2026-12-22)

## What happened

From the code review, shown with a vitest and not seen in the walk: with no island study and a 422 from control-strategy, `ControlChapter` renders nothing, while Expert prints the message.

## Cause

`proposed` needs `control.data`; an error returns null.

## Suggested fix

Show the chapter with the message on a 422; keep it hidden for the 409 of a project that is no hub.
