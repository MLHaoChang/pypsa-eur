<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 409/404 on every load of a DC project

Status: ready-for-agent
Type: bug
Model: Sonnet. Review: GK B.
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` (errors seen on both templates).

## Problem

Opening either DC project fires, on every load:
- `GET /api/projects/{p}/time-base-fidelity` → 409 `time_base_not_linked`;
- `GET /api/projects/{p}/intent-comparison` → 404;
- `GET /api/gridspine/{p}/status` → 409.

Each logs a console "Failed to load resource". They are expected states ("not linked", "not run", "not a gridspine project"), not errors.

## Acceptance criteria

- [ ] Each route answers 200 with a state the panel renders as `not_run` or "Not yet available" (UX (aa), (am)), or the client does not call it when the project cannot have it.
- [ ] Opening a fresh DC project logs no 4xx in the console.
- [ ] Tests on the three routes' empty states.

## Likely files

`backend/routers/` (time-base fidelity, intent comparison, gridspine status), `frontend/src/api/` callers.