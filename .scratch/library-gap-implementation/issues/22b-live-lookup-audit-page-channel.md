<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-22b: the Admin "Live lookup" audit page lists ENTSO-E rows with no channel label

Status: ready-for-agent
Type: implementation
Priority: P3
Group: Shared
Blocked by: LG-22 (#3031)
Model tier: sonnet
Size: S
Gated: no
Review: GK B (security)

## Gap

LG-22 writes its ENTSO-E rows to `live_fetch_audit` with `channel='entsoe'`. `live_fetch_admin.audit_page` has no channel filter and does not return `channel`, so an org admin looking at the Live lookup audit sees an ENTSO-E fetch as "Allowed" while live lookup is off, and the ENTSO-E switch change as "Setting changed, Other (market_prices_org_enabled)". Found by the GK B second pass on #3031.

## Proposed scope

Return `channel` from `audit_page` and label it in the Admin audit view, or filter the page to `live_lookup` and give ENTSO-E its own view. Tests: an ENTSO-E row is labelled or absent; a live-lookup row is unchanged.

## Acceptance

- An ENTSO-E row is never shown as a live-lookup event.
- The existing audit-page tests are unchanged.
