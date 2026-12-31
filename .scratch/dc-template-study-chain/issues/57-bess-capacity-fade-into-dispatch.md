<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 57 BESS capacity fade fed back into the dispatch

Status: needs-triage; partly done (#3168), checked 2026-12-30; left: Battery wear now lowers the earnings in the investment case, but the hour-by-hour operation still assumes a new battery every year.
Model tier: opus
Review: GK A
Blocked by: 45
Size: M
Source: GK A plan verdict on issue 45 (C7; GK A (42) ruling 1)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

Issue 45's degradation model (`services/finance/degradation.py`) reports a battery's capacity fade by year and sets its replacement year, but the fade does not reach the dispatch: every operating year dispatches the battery at its nameplate energy capacity. Later years' battery energy and arbitrage are therefore optimistic; the lifecycle-cost ledger discloses this as ignored. Feed the state of health back, for example by derating the energy capacity per investment period or per finance operating year (with the dispatch re-valued or scaled), and drop the disclosure.

## Acceptance

- A battery at 85 % state of health dispatches against 85 % of its energy capacity in that year (hand-computed test)
- The replacement year restores the full capacity
- The ledger's "disclosed as ignored" row for fade is gone
- The before/after template results are stated (MONEY-YR-SEED-1 pattern)
