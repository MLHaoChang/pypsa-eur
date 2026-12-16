<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15b Chat reads a party's NPV across scenarios

Status: ready-for-agent
Parent: 15 (K5 slice 2, `PartyScenarios.tsx`).

## Problem

`GET /api/results/party-scenarios` returns one party's NPV change per scenario (read from each scenario's stored report). The Results table shows it, but no chat tool reads it, so the assistant cannot answer "what does the tenant gain in each scenario?". Held by this spec until a read tool is built.

## Acceptance criteria

- [ ] A read tool serves `GET /api/results/party-scenarios` with the route's own states and sentences, never 0 for a missing figure.
