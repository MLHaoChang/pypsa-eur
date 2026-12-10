<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 08 Results › Commercial & finance holds only the investment case: add Bill and Contracts & revenue (R5)

Status: done except Parties (live walk 2026-12-10); Parties waits on the party board
Model: claude-sonnet-5-5
Review: UX
Blocked by: none (Parties waits on the party board)
Size: M
Design: `.scratch/project-workflow/card-workspaces.md` §3.5 and §8 row R5. Owner decisions: RES-CARDS, CARD-WS.
Source: gap review 2026-11-21, design map.

## Problem

`CARD_GROUPS.commercial.tabs` (`pages/results/groups.ts`) is only `investment_case`. The design's Bill (the site's energy bill by tariff component), Contracts & revenue (the CFE score's UI, PPA settlement) and Parties tabs do not exist. Their data partly exists in the value-flow and finance services.

## User-visible impact

A user who set tariffs and PPAs in section 7 cannot see the bill or the contract revenue those inputs produce, only the investment case.

## Question for the owner

1. **(Recommended) Bill and Contracts & revenue now, Parties after the party board.** Two Sonnet PRs that read existing services and add no engine change.
2. All four tabs together after `site-commercial-ux/04`, so one package does the whole Commercial group.
3. Defer: the investment case is enough until a commercial template user asks.

## Acceptance criteria (option 1)

- [ ] Bill: per tariff component, per year, in the project currency, with units. It equals the figure the investment case uses for the electricity cost (a test with a hand oracle).
- [ ] Contracts & revenue: per contract (PPA, export), the volume, price and revenue, and the CFE score where the run has one.
- [x] (walk 2026-12-10, see Comments) End to end in the real app: on an IPP or C&I template after a run, Results › Commercial & finance shows Bill and Contracts & revenue, and their totals match the investment case's lines.

## Likely files

`pypsa-gui/frontend/src/pages/results/groups.ts`, new `pypsa-gui/frontend/src/pages/results/BillTab.tsx` and `ContractsRevenueTab.tsx`, the value-flow read routes in `pypsa-gui/backend/routers/results.py` (read only).

## Comments

Triage 2026-12-01: Owner decision TRIAGE-1201: Bill + Contracts now, Parties after the party board.

Claude session 2026-12-04 (option 1, GR08-EXPORT-1): Bill and Contracts & revenue shipped in the PR on `claude/guided-results-08-commercial-tabs`, with a small read-only `export` block on `GET /results/billing`. Parties is not built: this issue stays open for it, after the party board.

Live walk 2026-12-10 (master 5d7dbf70, real API + Vite, template Renewables IPP with battery, site anchor set, Run LOPF solved in 9.75 s, 8,760 snapshots, Expert mode):
- Bill tab: Network charges €19.6k, Injection €0, Total €19.6k. The Investment case's own Bill sub-tab shows network_charges 19,592.49, Total 19,592.49; the Participants table shows retailer received 19,592.49. They agree to the cent.
- Contracts & revenue: PPA wind −€549k (offtaker received 548,716.34), PPA PV €172k (offtaker paid 172,016.08), Export revenue €16 m (market paid IPP 16,453,688.72, IPP received 16,625,704.80 = export plus PV PPA). They agree with the Participants lines.
- Shots (light and dark): `.scratch/guided-results/shots/08-ipp-{light,dark}-{bill,contracts_revenue}.small.png`.
- Seen, not fixed: the group header pill reads "Investment case not run yet" while the Participants and money-flow figures are shown; the Export amount is shown as "€ 16 m" (two significant figures) beside exact volumes.
