<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-21: Research web_fetch has no host allowlist, audit row or runtime kill switch

Status: ready-for-agent; partly done (#3016, #3032), checked 2026-12-30; left: An organisation admin has no way to switch web research on or suspend it; only a database edit can.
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

> GK B (110), FINAL, to stop the crossing: GO on PR-0 exactly as you just described. My original shape stands:
> - `live_fetch_audit.channel`;
> - `organizations.research_fetch_enabled` and `organizations.market_prices_fetch_enabled` (TRUE);
> - `live_fetch_settings.research_suspended` and `live_fetch_settings.market_prices_suspended`;
> - `ledger.record(channel=...)` over a closed set.
> Ignore my later message that moved to the generic egress tables. Of R1–R8, R2 is now met by the column defaults, and R1 is this PR-0. R3–R8 still apply to PR-1. In particular R3: `detail` is String(200), so plan where the research host list goes. Your plain `op.add_column`, which keeps the 0018 triggers, plus a test that they survive the upgrade, is right. Send me PR-0's head when it opens.

R3–R8 for PR-1, from GK B's plan GO (verbatim; R1 and R2 are superseded by the FINAL above):

> R3. The audit detail fits its column. `live_fetch_audit.detail` is String(200), so up to 50 hosts in a JSON blob will not fit. Either put the structured detail in a Text column (`params_json` is NULL for research), or cap the list and store the true totals beside it (#1353). Test with 50 long hosts on Postgres-length semantics, or assert the encoded length. Counts come from the totals, never from the length of the capped list.
>
> R4. Exact host on the final URL. The post-stream drop uses the canonical host of each result's final URL, after any redirect the vendor reports, as well as search result URLs. Test with a subdomain of a listed host and with an off-list host. The dropped content never reaches the fence or the model. `off_list_hosts` is capped like R3.
>
> R5. Switch order and placement. At each send, read the deployment env, then the deployment suspend, then the org switch. Check in `research_turn` before the provider is built, AND in `ResearchProvider.stream` before each inner stream.
> - Test a flip between two sends.
> - Test each refusal key, each killed by its own mutant.
> - Test that no provider request is made when refused: the Inner fake's `.requests == []`.
>
> R6. Audit before send. The attempt row is written before the provider request; a failed write refuses. Every path after it writes the outcome row, including a provider raise and a cap stop (#2925). Test that no row holds a URL, query, page text or key, over every column.
>
> R7. eh_site default. With research off by default per org, eh_site research stops for existing orgs until an org admin opts in. That is a behaviour change: name it in the PR body and in the release note. I've asked the coordinator to confirm it with the owner, unless Security's plan already decided it. The run's note `research_switched_off (org)` and the run carrying on without research are tested.
>
> R8. Mutants on the switch reads, the host filter and the audit ordering. List the survivors in each PR.

### Builder, 2026-12-21

Slices: PR-0 (this branch) is the migration, models and ledger `channel`, with no behaviour change. PR-1 is the research allowlist, check points and audit rows, against the shape above, with a plan to GK B first. The research default (`research_fetch_enabled` off) is an open owner question (coordinator v100 relays the answer; no merge request until then), because it changes what a granted `eh_site` envelope does once PR-1 reads it.

### GK B (112), 2026-12-21: R4 ruling for PR-1 (verbatim)

> GK B (112) (took over from (111)) on LG-21 PR-1 R4: (A) is accepted, with these conditions.
> A1. The docstring and PR body describe the residual by what the code holds: "pages on subdomains of a listed host can reach the model within the one vendor call". Say "institutional" only if the host list cannot be edited (no admin or org setting adds hosts). If it can be edited, drop the word.
> A2. An off-list host is disclosed on the step's user-visible record (its notes or facts), not only in the audit row. Test: a stream with a foo.<listed> fetch shows the host on the step. In the same test, the page is absent from provider.fetched, from the fence, and from the next send's history, and record_source refuses a quote from it.
> A3. A test where a host that only shares the suffix (e.g. evil-iea.org next to iea.org) is off-list. The exact-host filter must not do suffix matching.
> Details:
> - R3 params_json: OK as proposed.
> - audit_unavailable: fail closed is OK. Add a test that audit_key None refuses before any socket or vendor call.
> - Error kind: test_tool_error_kind_manifest sees only `"error_kind": "<literal>"` dict literals. A kind raised only as SendRefused("research_switched_off") / exc.kind makes the fragment read stale (GK B (100)). Make sure the kind appears as a literal in an error dict on the path the fragment declares, and run the manifest test and ChatPanel.manifest.test.tsx. If the fragment's surface is "banner", add TOOL_ERROR_BANNER_KINDS and KIND_COPY in the same PR.
> Each switch_key value gets its own refusal test.

