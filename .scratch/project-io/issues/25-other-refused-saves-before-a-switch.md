<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 25 A switch goes on after other refused saves and loses the open network

Status: needs-triage
Review: GK app + Security
Blocked by: none
Size: S
Source: security review of "a save asks before it removes a project's stored results" (2026-12-28), by reading; not reproduced yet

## Problem

Opening another project, creating one, opening a project file and closing the tab
save the open network first. `saveBeforeLeaving`
(`pypsa-gui/frontend/src/utils/projectActions.ts`) asks only when that save is
refused with `stored_results_replaced`. After any other refusal or a failed
request (someone else's edit lock, a study in flight, the server's name checks)
the switch goes on, and unsaved changes can be lost with only a line in the log
panel. The scenarios panel already asks in every case.

## Done when

Every refused or failed save before a switch asks "Leave without saving?", with
the reason in the question, and a test per kind. A user who only views a project
(read-only, nothing to save) is not asked.
