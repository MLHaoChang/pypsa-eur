<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 74 — The connection limit field's hint overstates a tie that carries part of its rating

Status: needs-triage
Review: UX
Blocked by: none
Size: S
Source: te 51 (UX 42 on #2414)
Severity: misleading words
Area: UI (`components/gridReadiness/ConnectionLimits.tsx`, `ConnectionLimitLine`)

## What

The Connection limits drawer edits each import Link's `p_nom` as "Connection limit" with the hint "The most the site can draw through this connection." Since te 51 the limit a person reads elsewhere (readiness, the report, te 18's Summary note) is `p_nom` × the Link's largest `p_max_pu`. On a tie with `p_max_pu` below 1 (say 0.5 on a 20 MW tie), the field shows 20 MW with that hint while the site can draw 10 MW.

te 51 already relabels the field "Connection rating" on a tie that carries no power (`p_max_pu` 0, the server's off-grid `note`).

## Expected

Where the server's `connection_limit.mw` is below `rating_mw`, the field reads as the rating and the hint names the limit the site can draw (the server's figure, never computed on the client).
