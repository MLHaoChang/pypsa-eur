<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 22b The "Cover the loss of a unit" result in chat

Status: done
Review: GK A
Blocked by: 22
Size: XS
Source: DC 22 PR B (surfaces), the route-parity declaration for its new read route

## What

Issue 22's PR B adds the read route `GET /api/results/scuc` and the "Cover the loss of a unit" card on Results ›
Summary. Chat cannot read it yet: the route is declared `held-by-spec` against this issue. The owner chooses its
chat disposition, as for the plan-vs-operation gap (DC25-POINTER-1):

- a UI pointer: chat points to the card on Results › Summary (a `ui-pointer` declaration with the owner decision
  replaces the `held-by-spec` one); or
- a typed read tool over `services/solver/scuc_view.read`.

## Acceptance

- `smoke/assistant_route_parity.py --check` passes with the chosen declaration or tool, and this issue is closed.

## Comments

2026-12-04: Owner decision SCUC-CHAT-1: a UI pointer. Chat points to the "Cover the loss of a unit" card on Results › Summary; the route's declaration is `ui-pointer` (SCUC-CHAT-1) instead of `held-by-spec`. No chat tool now.
