<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-21: Research web_fetch has no host allowlist, audit row or runtime kill switch

Status: ready-for-agent
Type: implementation
Priority: P2
Group: Shared
Blocked by: none
Model tier: opus
Size: M
Gated: yes (security)
Review: GK B (security)
Baseline: found by LG-19 on master `587994d1`.

## Gap (C8, from LG-19)

`pypsa-gui/backend/harness/providers/research.py` lets the vendor's server tools search and fetch the open web in a study run.

- **Allowlist missing.** `server_tools` (`research.py:69-86`) sends no `allowed_domains` or `blocked_domains`; any URL the model picks can be fetched. Only per-call `max_uses` 3/3 and `max_content_tokens` 20000 bound it (`:37`).
- **Audit missing.** `FetchedSource` (`:89-104`) and the `runner/frame` events (`harness/research.py:337`) are not an append-only, org-scoped decision log with host, refusal and bytes.
- **Runtime kill switch missing.** Only the per-run envelope flag (`harness/research.py:160-167`, `harness/send_reservation.py:362`) and the cap stop it; no deployment or org switch.

- **Default-on in the shipped profile.** The envelope default is off (`services/run_envelope.py:329`), but `eh_site` proposes `research.allowed=True` with a EUR 2 cap (`services/run_profiles.py:516`), so granting its envelope turns open-web research on. The grant is the only control.
- **Existing stops are coarse.** `PYPSA_GUI_HARNESS_RUNNER` (`runner.py:1341`) is a startup-only off for all runs; per run, `run_stop` revokes the envelope.

Present and not part of this gap: cost caps, fetched pages fenced as untrusted data, research reachable only inside a granted study run (`runner.py:1016-1031`).

## Proposed scope (a plan first, to GK B)

Pass the vendor's domain filter from a shipped exact-host list (reuse `services/library/live_fetch_policy.py` `Allowlist` where it fits, or a research-specific list reviewed the same way); add a deployment and org switch read at each send; write an audit row per research send (hosts returned, count, cap). Tests: a request body carries the filter; a switch off sends no request; an audit row per refusal.

## Acceptance

- The request body of every research send names only allowlisted domains.
- With the switch off, no provider request is made, and the refusal is audited.
- Fence and cap tests stay as they are.

## Comments

### GK B (110), 2026-12-21: shared shape and PR-0 GO (verbatim)

> GK B (110): the shared shape for LG-21 (research web_fetch) and LG-22 (ENTSO-E). It is settled so the two do not add competing migrations; it reuses the SCU 05 live-fetch store and adds no new audit table. I'll review your plan against it when you send it.
>
> Ownership. LG-21 (you) owns the only migration, `0019`, in a small first PR (LG-21 PR-0). That PR holds the migration, the model fields and the ledger's channel argument, with no behaviour change, and merges first. LG-22 adds no migration: it rebases on PR-0 and only writes rows and reads its switch.
>
> Shape (migration 0019):
> 1. Audit. Reuse `live_fetch_audit` and add one column: `channel` String(16), NOT NULL, server_default 'live_lookup', so existing rows read as live_lookup. Values: 'live_lookup' | 'research' | 'entsoe'.
>    - Every row goes through `live_fetch_ledger`'s existing writer: an attempt row, then an outcome row on every path, socket errors and raises included (#2925).
>    - The existing redaction applies: query `?q=<HMAC>`, no body, no credential.
>    - Research puts the provider/vendor id in `template_id`. ENTSO-E puts zone and year in `params_json`.
>    - No other new audit columns. If you need one, ask me first.
> 2. Org switch. Add `research_fetch_enabled` and `market_prices_fetch_enabled` to `organizations`, beside the existing `live_fetch_enabled` and in the same pattern.
>    - Writes go through `live_fetch_admin`'s switch path, each with its own `switch_key`, so every change writes the existing `changed_row` audit.
>    - Defaults are each PR's Security question. Ruling #2991: an "off by default" claim is checked against every shipped profile. Each PR states its default and why. A default that changes current behaviour goes to the owner through the coordinator.
> 3. Deployment switch. Add `research_suspended` and `market_prices_suspended` to `live_fetch_settings`, super-admin only like `suspended`.
> 4. Check points. Each channel re-reads the deployment switch and then the org switch at every send (research) or before `_download` (ENTSO-E). Switch off means no outbound request and an audited refusal with a literal reason. Test both switches and both orders.
> 5. Postgres. The 0018 triggers and locks are a named CI gap (SCU 05). The 0019 upgrade and downgrade run on SQLite in a test, and the PR names the Postgres gap.
>
> The admin UI for the new switches is outside both PRs unless your plan says otherwise; PR4c2b's admin page can pick them up later.

> GK B (110), addition to the shared shape for LG-21 PR-0. Migration 0019 sets `organizations.market_prices_fetch_enabled` to server_default TRUE, because ENTSO-E works for every org today. Pin that default in a test. `market_prices_suspended` defaults FALSE. Your own research defaults remain your Security question. LG-22 is ready and waits on PR-0, so please open PR-0 first: migration, models and the ledger `channel` argument, with no behaviour change.

### Builder, 2026-12-21

Slices: PR-0 (this branch) is the migration, models and ledger `channel`, with no behaviour change. PR-1 is the research allowlist, check points and audit rows, against the shape above, with a plan to GK B first. The research default (`research_fetch_enabled` off) has gone to the owner through the coordinator, because it changes what a granted `eh_site` envelope does once PR-1 reads it.

