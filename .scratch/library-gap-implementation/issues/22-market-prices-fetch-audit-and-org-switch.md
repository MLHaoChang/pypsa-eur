<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-22: ENTSO-E fetch has no audit row and no per-org switch

Status: done (#3031); merged 2026-12-22, checked against master 2026-12-30
Type: implementation
Priority: P3
Group: Shared
Blocked by: none
Model tier: sonnet
Size: S
Gated: no
Review: GK B (security)
Baseline: found by LG-19 on master `587994d1`.

## Gap (C8, from LG-19)

`pypsa-gui/backend/services/market_prices.py` already has a fixed host (`:55`), no redirects (`:427`), a 16 MiB and timeout bound (`:57-58`), the token kept out of logs, and numbers-only parsing. Missing:

- **Audit.** A fetch leaves only the cache file and landing meta (`_write_cache` `:521`); no row says who fetched which zone and year, when, or why it was refused.
- **Per-org switch.** The only stop is the super-admin deleting the token (`routers/market_prices.py:101-103`), which stops every org.

The token and cache are deployment-wide, shared across orgs (`market_prices.py:479`). The path is reachable only from the writer-gated user route `POST /{name}/market-prices/day-ahead`, not from chat.

## Proposed scope

Write one audit row per fetch or refusal (reuse the append-only table of `live_fetch_ledger` or a small sibling; no token in a row), and read an org switch before `_download`. Tests: a refused fetch makes no request and leaves a row; a row never holds the token.

## Acceptance

- Each fetch and refusal has a row; the switch off makes no request.
- Existing token-redaction tests unchanged.
