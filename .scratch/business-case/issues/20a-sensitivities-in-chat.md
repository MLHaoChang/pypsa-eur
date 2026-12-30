<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 20a The investment case's sensitivities in chat

Status: needs-triage; partly done (#3008, #3033), checked 2026-12-30; left: Chat can run one sensitivity step, but cannot read the results or start and stop the full run.
Model: claude-opus-5-5
Review: GK B + UX
Blocked by: none
Size: M
Source: issue 20. The sensitivities shipped without a chat tool (not_via_chat entry `investment_case_sensitivities`, disposition `manual`).
Severity: minor

## Problem

The sensitivities' routes have no chat tool, so the assistant cannot start the run, follow it, stop it or read its tornado:

- `GET /api/results/investment_case/sensitivities`
- `POST /api/results/investment_case/sensitivities`
- `POST /api/results/investment_case/sensitivities/abort`

A user who asks in chat how NPV moves if the PPA price is 10 % lower is pointed to Results › Investment case › Sensitivities.

## Fix

A read tool that reports each step's state and its NPV and IRR in the section's words (`pages/results/investment/SensitivitiesSection.tsx`), and start and stop tools behind the usual confirmation (ten queued re-solves, minutes each). Then drop the `held-by-spec` declarations in `pypsa-gui/backend/smoke/assistant_route_parity_declarations.d/claude-business-case-20-sensitivities-view.json` and the not_via_chat entry.

## Comments
