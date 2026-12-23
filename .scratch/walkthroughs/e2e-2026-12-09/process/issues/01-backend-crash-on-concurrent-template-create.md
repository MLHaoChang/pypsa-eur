# Process walk 01: The backend process segfaulted (libhdf5) when two projects were created from templates at the same moment

Status: fixed in PR (e2e-2026-12-22 shared walk): the crash. The damaged-project error is e2e-2026-12-22/shared 11
Severity: major
Area: process (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

Two 'From template' creates sent together (Mining Concentrator and Renewables IPP) killed the API process (kernel: `trap stack segment ... libhdf5`). The two project folders were left on disk. Both then failed to solve in about 1 s with unrelated messages ('window must be > 0'; 'Objective function could not be created. Please make sure the components have assigned costs.'). After deleting and re-creating them one at a time, both solved.

## Why it matters

A user with two tabs, or the assistant creating projects while a person clicks, loses the server mid-write and keeps half-written projects that look healthy but cannot run. The error text points at the model, not at the damaged project.

## Suggested fix

Serialise template creation (and other netCDF writes) behind one lock, or write to a temp folder and rename on success; refuse to list a project whose write did not finish. Backend and app files: GK B. Not fixed here: it is not small and it is in the app backend.

Files: pypsa-gui/backend/routers/projects.py (from_template), project writes via pypsa netCDF
