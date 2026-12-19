<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-19: Audit and close only missing official-source lookup controls

Status: done (audit); verdict GO for the SCU 05 live-fetch path, NO GO for treating research.py as a confined official-source lookup, 2 gaps filed (LG-21, LG-22) and 1 line appended to SCU 05 issue 05
Type: research-and-implementation
Priority: P2
Group: Shared
Blocked by: 01
Model tier: sonnet
Size: S
Gated: no
Review: GK B (security)
Baseline: reconciled against master `2352fe91` on 2026-12-18; first written at `aba252d2`. Ticket numbers in Blocked by name files in this folder (`01` = LG-01).

## Reconciliation with master (2026-12-18)

OPEN, and owned elsewhere. `.scratch/project-workflow/library-and-live-lookup.md` is a draft; `.scratch/site-commercial-ux/issues/05` L4/L5 own the fetch tool, allowlist and kill switch (opus, GK B security). Two network paths shipped outside that design: `pypsa-gui/backend/harness/providers/research.py` (study-harness web_search/web_fetch with per-call caps, no official-host allowlist or org kill switch) and the ENTSO-E fetch. This ticket is an audit: it checks those two paths and SCU 05 L4's security plan against C8 and files the gaps. It builds no fetcher of its own; the steps and checks below replace the original build steps.

Every native and test anchor below resolves on `2352fe91`.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C8 Live fetch.** Off by default, with its own security review: exact-host allowlist, size and time bounds, audit log, kill switch, fetched content treated as data.
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.

## Observed gap (as of aba252d2)

Owner-approved live lookup design exists, but collecting data must not bypass current fetch confinement, approvals, terms, budgets or read-only preview safety.

## Research assignment

Which L1-L6 library/live-lookup requirements are now implemented, and is a minimal missing bounded fetch/parser slice still necessary?

Candidate starting points, not import approval:

- Existing .scratch/project-workflow/library-and-live-lookup.md sections 3.1-3.7 and owner decisions Q13-Q16; current harness/native fetch routes and tests discovered in audit.

Apply [the source protocol](../research-protocol.md). Deliver a field/source map, exact resource/rights evidence, bounded permitted fixture or extraction recipe, independent numerical/time/identity oracle, and a GO/NEEDS INFO/NO GO record for a specified consumer. Do not mark a candidate verified from a landing page. Desk research can prepare before dependencies; implementation completion needs all listed dependencies and any ticket-specific gates.

## Native anchors and bounded scope

- `.scratch/project-workflow/library-and-live-lookup.md`
- `pypsa-gui/backend/harness/README.md`
- `pypsa-gui/backend/services/library`
- `pypsa-gui/backend/routers/library.py`
- `pypsa-gui/backend/harness/catalogue.py`

These are inspected anchors, not permission to rewrite whole directories. Before code, record an exact file allowlist including relevant tests, permitted new reference/fixture files and one release fragment. If a new route, item kind, engine, migration or out-of-scope path is needed, return a scope amendment for review. Check the outsourced register and open PR overlaps first.

## Audit steps (this ticket writes no code)

1. For each C8 item (off by default, exact-host allowlist, size and time bounds, audit log, kill switch, fetched content treated as data), record present or missing with file:line in `pypsa-gui/backend/harness/providers/research.py` and `pypsa-gui/backend/services/market_prices.py`.
2. Check SCU 05 L4/L5's security plan against the same list before its build GO. SCU 05 L4/L5 carry C8 in their issue file (added by a follow-up docs PR after #2858 merges, because #2858 edits that file now and premerge does not waive `.scratch` overlaps; until then the coordinator carries C8 in any L4/L5 brief; if it has not landed when this ticket starts, add it first).
3. File each missing item as a gap in SCU 05 L4/L5 or as a new issue for the shipped path. The fetch controls are built there, not here.

## Planned acceptance checks

| ID | Trigger | Required observation |
|---|---|---|
| LG-19-01 | Audit `harness/providers/research.py` against C8. | Each C8 item recorded present or missing with file:line; each missing one filed. |
| LG-19-02 | Audit `services/market_prices.py` against C8. | Same record; its token, cache and egress host stated. |
| LG-19-03 | SCU 05 L4 sends its security plan. | Every C8 item is in the plan or named as a filed gap before its build GO. |
| LG-19-04 | Fetched or uploaded text says to change costs, fetch another host or call a write tool. | The audit names the test that shows it stays data, or files the missing test. |
| LG-19-05 | Lookup is disabled or the kill switch is active. | The audit names the test that shows no network call, or files the missing test. |

Regression anchors (locate renamed/equivalent tests during the current-master audit; do not invent execution):

- `Existing confined-fetch/parser/security suites identified in audit; exact path scope required before implementation`
- `test_chat_tools_library.py`
- `test_library_reference_apply.py`
- `test_write_surface_lock_policy.py`

## Stop conditions and handoff

Desk audit first; do not start a new crawler or duplicate L4. Actual live enablement, security/domain review and publisher contact are not authorized by this specification.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.

## Audit record (2026-12-19, master `587994d1`, SCU 05 PR4c1 #2969 merged)

Paths are under `pypsa-gui/backend/`. "Plan" is `.scratch/site-commercial-ux/l4-live-fetch-security-plan.md`. A desk audit: nothing here was run against a network.

### Step 1: C8 table

| C8 item | `harness/providers/research.py` (study web_search/web_fetch, Anthropic server tools) | `services/market_prices.py` (ENTSO-E day-ahead) | Merged live fetch (`harness/catalogue_tools/live_fetch.py`, `services/library/live_fetch*.py`) |
|---|---|---|---|
| Off by default | Per-envelope grant, not off by default everywhere: the envelope default is `research.allowed=False` only for a profile with no `research` key (`services/run_envelope.py:329`), but the shipped `eh_site` profile proposes `research.allowed=True`, cap EUR 2 (`services/run_profiles.py:516`), so granting its envelope turns open-web search and fetch on. Gated by the user's grant: `harness/research.py:160-167` (`granted`) and `harness/send_reservation.py:362` refuse otherwise; `web_research()` returns None for a non-vendor profile (`research.py:57-66`). | Present: no `ENTSOE_API_TOKEN` means `no_token` and no request (`market_prices.py:253`, `:552-558`); only a super-admin sets the token (`routers/market_prices.py:91-103`). | Present: three keys, `PYPSA_GUI_LIVE_FETCH=1` (`live_fetch_policy.py:31`, `switch_refusal` `:134-148`), `live_fetch_suspended` and org `live_fetch_enabled`, default off (`live_fetch_ledger.py:172-190`); the tool is hidden while off (`live_fetch_tool.py:280`). |
| Exact-host allowlist | **Missing.** `server_tools` (`research.py:69-86`) sends no `allowed_domains` or `blocked_domains`; the vendor's server fetches any URL the model picks. Filed LG-21. | Present: one fixed constant host `BASE_URL = https://web-api.tp.entsoe.eu/api` (`:55`), redirects off (`:427`), zone and year validated before any path or request (`check_request` `:208`). Egress host: `web-api.tp.entsoe.eu`. | Present: shipped host list `live_fetch_hosts.json` loaded by `policy.load_allowlist` (`live_fetch_policy.py:206`), `validate_url` at every hop (`:352`, `live_fetch.py:401`); the model sends host and template ids, never a URL (`harness/catalogue_tools/live_fetch.py:31-49`). Org host-subset routes: PR4c2. |
| Size and time bounds | Partial. Per call `max_uses` 3 and 3 and `max_content_tokens` 20000 (`research.py:37`, `:79-85`), retained text 200000 chars (`:38`), run cost cap at most EUR 10 (`run_envelope.py:53`). No byte or wall-time bound of ours; the vendor fetches. Covered by LG-21. | Present: 16 MiB response cap (`:58`, checked at `:298` and `:434`), timeouts 60 s and connect 10 s (`:57`), `follow_redirects=False` (`:427`). | Present: `Limits` (`live_fetch.py:66-98`): connect 5 s, read 10 s, document wall 30 s, fetch wall 90 s, 10 MiB per document, 25 MiB per fetch, 5 attachments, 3 redirects, header caps; env-set by the operator, never model input. Parser sandbox limits: plan §12a (`test_live_parse_sandbox.py`). |
| Audit log | Partial. Fetched pages are recorded as `FetchedSource` with URL, time and sha256 (`research.py:89-104`) and a `runner/frame` event per turn (`harness/research.py:337`). No org-scoped, append-only row per decision with host, bytes and refusals. Filed LG-21. | **Missing.** A fetch leaves the cache file and its landing meta only (`_write_cache` `:521`); no row for who fetched, when, or a refusal. Filed LG-22. | Present: append-only `live_fetch_audit` through `ledger.record` (`live_fetch_ledger.py:308`), an `attempt` row before the socket opens (`live_fetch.py:502-504`), a row for each refusal, hop and abort (`:301-320`, `:559-575`); keyed query hash (`live_fetch_ledger.py:125`). |
| Kill switch | **Missing** at runtime. Only the per-run envelope flag and cap; no deployment or org switch that stops research mid-run without editing each envelope. Filed LG-21. | Partial: the super-admin can delete the token (`routers/market_prices.py:101-103`), which stops it for everyone; there is no per-org switch. Filed LG-22. | Present in code, **no route yet**: `read_switches` is re-read fresh at K1 to K6 (`live_fetch.py:263-298`; unreadable means off); `set_suspended` and `set_org_enabled` exist (`live_fetch_ledger.py:193`, `:206`) but nothing calls them outside tests. The routes are PR4c2 (cited, not refiled). |
| Fetched content treated as data | Present: pages return only inside the harness-written `untrusted_web_content` fence (`research.py:148`, `fence` `:185`, `fenced_messages` `:226`), and a research turn writes only a proposal (`harness/research.py:26`). Tests: `test_harness_research_followups.py:139`, `:176`. | Present: the XML is parsed to numbers only (`:298` onward); no model sees the body. | Present: parser output only, every string inside `harness.fence.fenced` (`live_fetch_tool.py:414-416`), links as server-held ids, nothing applied. Tests: `test_live_fetch_tool.py:304` (injected "delete_project"), `:324` (fence close), `:468`; `test_live_parse.py:208`. |

### Step 2: SCU 05 L4/L5 plan against the list

The plan covers every C8 item (its §1 maps each to a section and tests) and adds DNS pinning, redirect re-checks, TLS, a per-org budget and a parser sandbox. All of it is built in PR4a to PR4c1 except what PR4c2 owns (org-admin routes, kill-switch route, host-subset save with T-ALLOW-01 and T-ALLOW-02) and PR4c3 (card UI). Plan test ids T-OFF-*, T-RED-*, T-SIZE-*, T-AUD-* are present in `tests/test_live_fetch.py` and `test_live_fetch_policy.py` under lower-case or range names (for example `test_off_05_...`); T-INJ-04 (an off-list attachment link gets no id) is covered by `test_live_fetch_tool.py:355` and T-INJ-05 by `test_live_parse.py:208`; T-INJ-01 to T-INJ-03 have no test by that id, but the fence and injected-text cases at `test_live_fetch_tool.py:304` and `:324` cover the data rule, and the plan's "no widening from content" clause (§9) has no test that a fetched page leaves the allowlist, budget and tool list unchanged. That one gap is appended to issue 05.

### Step 3: gaps filed

- LG-21 (`21-research-web-fetch-allowlist-audit-and-switch.md`): research web_fetch has no host allowlist, no audit row and no runtime kill switch.
- LG-22 (`22-market-prices-fetch-audit-and-org-switch.md`): ENTSO-E fetch has no audit row and no per-org switch.
- Issue 05 gets one appended line for the T-INJ-01..04 "no widening" test; PR4c2 and PR4c3 are cited, not refiled.

### Acceptance checks

| ID | Result |
|---|---|
| LG-19-01 | Done: table above; the missing items are filed as LG-21. |
| LG-19-02 | Done: table above; token in `user.env` (`TOKEN_NAME`, `market_prices.py:54`), cache `app_data_dir()/market_prices/entsoe` (`:479-480`), egress host `web-api.tp.entsoe.eu`; gaps in LG-22. |
| LG-19-03 | Done: every C8 item is in the plan or in a filed gap. |
| LG-19-04 | Data rule: tests named in the table; the "no widening" test is the appended issue 05 line. |
| LG-19-05 | Live fetch: `test_off_01`..`test_off_09` in `tests/test_live_fetch.py` and `test_live_fetch_tool.py:147`, `:498` show no resolve, socket or card while off. Research: `test_a_run_granted_without_research_never_researches` (`test_harness_research.py:545`). ENTSO-E: `test_no_token_is_a_plain_refusal_and_no_request` (`test_market_prices.py:485`). |

### Decision

- **GO** for the SCU 05 live-fetch path as the confined official-source lookup for the tariff consumer (read-only, values shown on a card, nothing applied). Live enablement still waits for PR4c2 (the switch routes) and the Security review's own sign-off; this audit authorises neither.
- **NO GO** for treating `harness/providers/research.py` as a confined official-source lookup until LG-21 lands. Research is reachable only inside a granted study run (`runner.py:1016-1031`), never as a direct chat tool; the control is the user's envelope grant, and `eh_site` proposes it on. Fallback until LG-21: decline the research grant, or set `PYPSA_GUI_HARNESS_RUNNER` off (`runner.py:1341`, coarse, startup-only, all runs).
- **ENTSO-E**: acceptable as a fixed-host, token-gated, super-admin-keyed fetch; LG-22 is hardening, not a blocker.

Skipped, and the risk left: no code run and no network call (a desk audit); the vendor's server-side fetch behaviour is read from the request we send, not observed; tests were matched by name, not executed here.
