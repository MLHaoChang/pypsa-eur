<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 26 The first save of an open network can overwrite another project

Status: needs-triage
Review: GK app + Security
Blocked by: none
Size: S
Source: review of that change (2026-12-28)

## Problem

An open network that belongs to no project (a file import, or the undo of one) can
be saved under the name of a project that already has a network. The server asks
only when that project has stored results (`_check_save_allowed`,
`pypsa-gui/backend/routers/projects.py`). Without them the save goes through and
replaces the other project's network. "Save as project" does not check the name;
"Save under another name…" does, but only in the app, so a project created in the
same moment is not covered.

## Done when

The server refuses that first save until the user says yes, whether or not the
project has stored results (ruling of the GK app review). The app shows the
question. "Save as project" then needs no check of its own. Saving the network
back into its own project after an undone import still works, with a yes.
Autosave writes nothing in that case and the project card says why.
