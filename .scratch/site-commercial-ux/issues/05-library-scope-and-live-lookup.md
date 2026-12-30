<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 05 Commercial library: no "Save to library", no shared scope, no "update available", no live tariff lookup (K2, L1–L5)

Status: ready-for-agent; partly done (#2844, #2858, #2886, #2901, #2925, #2942, #2969, #3002, #3015, #3025, #3043, #3045), checked 2026-12-30; left: Saving to the library and 'Update available' work; live lookup lists only test hosts, PPA lookup is unbuilt, and the assistant cannot list updates.
Owner: SCU05-L15-1.
Blocked by: 03 for the inline pickers
Design: `.scratch/project-workflow/library-and-live-lookup.md` §1–§3 and §5; commercial-finance.md §7 row K2. Related in flight: `project-io/03` (#1689: a project keeps a copy of each pinned payload).
Source: gap review 2026-11-21, design map.
Model: sonnet (L1–L3), opus (L4–L5: network, allowlist). Review: UX; GK B (library schema; L4 security).

## Problem

`pages/economics/CommercialLibraryPage.tsx` lists library items. Missing: "Save to library" from a project's tariff or PPA (L1), common/workspace scope (L2), "update available" on a pinned item (L3; #1689 records the pinned copy this needs), and the live lookup of tariffs and PPAs from an allowlist of official hosts (L4, L5). None is filed.

## User-visible impact

A tariff a user built in one project cannot be reused in the next, and a pinned item never says it is out of date.

## Question for the owner

1. **(Recommended) L1–L3 now** (Sonnet, after #1689 merges); L4–L5 later, behind their own security plan.
2. L1–L5 together as one planned stack.
3. Not now.

## Acceptance criteria (L1–L3)

- [ ] "Save to library" on a project's tariff/PPA creates a workspace-scope item that another project in the workspace can pick.
- [ ] A pinned item whose library version is newer shows "Update available", with what changed, and updates only on the user's click.
- [ ] End to end in the real app: save a tariff from project A, pick it in project B, edit it in the library, and see "Update available" in B.

## Likely files

`pypsa-gui/frontend/src/pages/economics/CommercialLibraryPage.tsx`, the library routes and service in `pypsa-gui/backend`, the section-7 pickers.

## Comments

### 2026-12-18 L3 PR2: chat disposition held

`GET /api/simulation/commercial/library_updates` (the pinned Library items with a later version) has no chat tool yet: a read-only tool that lists them, so the assistant can say what "Update available" means, is still to build. This issue holds the route until then.

### 2026-12-18 L3 PR2: plan-GO conditions (GK B (101) and UX (54), from the PR1 hand-off; recorded here as GK B (102) asked)

- Read-only route over `bundle_pins._newer` and `project_copies`: a pinned tariff, contract or connection agreement, pinned vs latest as a per-field diff; labels from `CONTRACT_FIELDS`, `CONNECTION_LABELS` and the tariff editor.
- 7a/7b: chip "Update available" with a visible key; the list "<label>: <old> → <new>" before the click, never a tooltip; a field the user edited marked "kept: you changed this" and left out; one action "Update to version <n>"; no button when nothing would change.
- Click is compare-and-swap on the pinned version (stale reads stale, never a partial update); a locally edited field keeps the user's value, tested per kind; the pin moves by hash and version.
- Needs: mutants table, lock policy and `_project_write_rules` rows if a POST is added (none is), real-app e2e (save in A, pick in B, edit in the library, "Update available" in B), light and dark `.small` shots.
- GK B: scope field to be added with `local` (later PR); origin-project display not built; a partly edited item is labelled as a whole (accepted limit).

### 2026-12-18 L4 PR3: GK B condition C8 (library gap plan, #2861), applies to L4 and L5

Recorded word for word from `.scratch/library-gap-implementation/issues/19-confined-official-source-lookup.md`, as GK B (102) ruled that a condition on code another issue owns is written into that issue:

- **C8 Live fetch.** Off by default, with its own security review: exact-host allowlist, size and time bounds, audit log, kill switch, fetched content treated as data.

The L4 security plan, with each C8 item traced to a section and its tests, is `.scratch/site-commercial-ux/l4-live-fetch-security-plan.md`. LG-19 step 2 checks it against C8 before any L4/L5 build GO.

### 2026-12-18 L4 PR3: org-added allowlist hosts are a later ticket (GK B (103))

In L4 an org admin may enable a subset of the shipped allowlist but cannot add a host, narrower than the design's "admin-managed per org" (`library-and-live-lookup.md` §3.6). Letting an org add hosts is its own later ticket, with its own security review: `.scratch/site-commercial-ux/issues/18-org-added-allowlist-hosts.md`.

### 2026-12-18 L4 PR4: where `validate_payload` runs, and the parser child's residual risk (GK B (103))

Plan §12/§12a say the parser "ends in `items.validate_payload`". `items` imports fastapi, which imports `http.client`, so the sandbox child cannot import it and still import no HTTP client. Accepted by GK B (103) at PR4's plan GO: the child (`services/library/live_parse.py`) builds the candidate and checks it against `models.commercial.Tariff`; the parent (`live_parse_sandbox.py`) treats the child's stdout as hostile (bounded read, strict JSON with no NaN/Infinity and a depth bound, a strict envelope, items and values matched to the server's profile) and then runs `items.validate_payload("tariff", …)`. PR4b and PR4c build on this split and do not reopen it.

Known residual, for the dedicated security review of PR4b: the child has OS rlimits, an empty environment, an empty working directory and a Python import blocker (HTTP/mail clients, `_socket`, `ssl`, `ctypes`; `socket` and `asyncio` are inert stubs, `asyncio` because typing_extensions < 4.16 imports `asyncio.coroutines` when pydantic_core loads), but no network namespace or seccomp filter. A native-code exploit in a parser library (pypdf, the XML parser) could still open a socket or spawn a process. On Linux, PR4b may add an unprivileged network namespace where one is available. `select`/`selectors` stay importable because stdlib `subprocess`, which pypdf imports, needs them.

Process spawning (GK B (b)): on Linux the bootstrap sets `RLIMIT_NPROC` to 0 and replaces every Python route to a new process (`os`/`posix` fork, exec, spawn, `system`, `popen`, `_posixsubprocess.fork_exec`). The kernel limit does not bind a process running as root (uid 0, or `CAP_SYS_RESOURCE`), so a root deployment (this dev container, some Docker images) has only the Python guard, and native code (a parser-library exploit) could still fork there; `ctypes`/`_ctypes` are blocked like the network modules (GK B R2: no parser import needs them). macOS has no `RLIMIT_NPROC` set at all: Python guard only. PR4b should run the API as a non-root user, or add the network namespace and a seccomp filter that also denies `fork`/`clone`/`execve`. The bootstrap refuses to start (exit 70, `child_exit`) if `socket` or `_socket` is already loaded before its blocker is installed.

### 2026-12-18 L4 PR4b: plan GO conditions B0–B9 and the slice plan (GK B (104))

Recorded word for word as GK B (104) ruled them for PR4b (#2901), with the later split.

**Slice plan.**

- **PR4b (#2901):** policy, ledger, migration 0017, models, the `test_alembic_sqlite` constants, conftest, gui-requirements and the operator doc. The §3/§4 cases are one module-level case table (`URL_CASES`, `DNS_CASES` in `tests/test_live_fetch_policy.py`) that the pure-policy tests drive. Migration 0017 has no usage or org_budget tables.
- **PR4b1:** `live_fetch.py` (resolve once, pinned connect, h11 framing, TLS, proxy, redirects, bounds), the TLS fixture server and the end-to-end §11 matrix, parametrized over the same case tables imported from PR4b's test module (audit-row and zero-resolve/dial asserts, TLS/proxy/size/type/time, K3–K6 in flight, B3/B5/B7).
- **PR4b2:** §10 budgets, migration 0018, T-BUD-01..07.
- **PR4c:** the tool, card and admin routes.

**Conditions.**

- **B0:** PR4c wires nothing to a caller or route until PR4b1 and PR4b2 have both merged. Put the slice plan in every body.
- **B1:** K1 refuses (key `root_process`, audited) when euid == 0. On Linux it also refuses when CapEff in /proc/self/status has CAP_SYS_RESOURCE or CAP_SYS_ADMIN. If the status file is unreadable, K1 refuses. On a platform where the parser sandbox's rlimits do not bind (Windows, for example), K1 refuses with its own key, unless that platform has a passing sandbox test. Each key gets a test and a killing mutant. Netns/seccomp go to issue 19, named in issue 05 and the operator doc.
- **B2:** h11 and idna (UTS-46) are new third-party imports. Run test_packaging_requirements at the trial merge and declare them; do not defer to PR4c. (Ruled at the #2901 review: certifi and h11 are declared in PR4b1, where they are first imported; idna in PR4b.)
- **B3:** no TLS or HTTP path of your own beyond h11 framing and the stdlib ssl. Pin these with tests: a chunked body, Content-Length together with chunked (refuse), two Content-Length headers (refuse), no framing, and a 1xx or upgrade response (refuse).
- **B4:** a server deployment never auto-creates the audit key. Without PYPSA_GUI_LIVE_FETCH_AUDIT_KEY (or a configured key file), K1 refuses with `audit_key_missing`, audited. Only the explicit PYPSAGUI_DEV / PYPSAGUI_LOCAL_MODE flag uses secret_key.load_or_create. The key is separate from SECRET_KEY (with a test), and it never appears in a log, an audit row or an error detail.
- **B5:** the attempt row is committed in its own transaction before the socket opens; a test raises at connect and finds the row. A failed audit write refuses the fetch. There is no update or delete path for either row kind, pinned by a test over the ledger's public functions. The query string is hashed in every row, the redirect hops' rows included.
- **B6:** K1–K6 each have a test that flips the switch at exactly that point and finds a refusal row naming the key, and every K is mutated. The switch is read fresh: a test changes the setting between two chunks. Local mode keys on the explicit flag only.
- **B7:** every A and AAAA answer must be global, or the hop refuses. The connect uses only the checked IP, recorded by the dial seam. Each redirect hop re-runs §3, §4 and the switches; test a redirect to a private IP and to a non-listed host. Proxy mode documents its residual (the proxy re-resolves) in the operator doc and never falls back to a direct connection.
- **B8:** the test CA and openssl fixtures never skip on CI; a missing openssl fails them, and a skip is allowed only off-CI, with a reason. A test pins that live_fetch_hosts.json holds only `.test` hosts. Check for a single alembic head at the trial merge. Run test_route_chat_disposition, test_project_route_acl_policy, test_write_surface_lock_policy and test_viewer_role_gate if the new tables touch any registry, and name the touched registry tests to the GK before editing them.
- **B9:** mutants.py on every module, plus hand mutants on every §3/§4 refusal, K1–K6, B1 and B4, with survivors and their reasons in the body. A survivor on a security guard is not "equivalent" unless the code path shows it.
- **Size:** #2901 is accepted over PR-SIZE-1 (noted for the owner).

Met in PR4b: B1, B2 (idna), B4, B5 at the ledger API, the policy-level switch reads, B8 (hosts file). Carried to PR4b1: B3, B5 at the socket, B6 K-points in flight, B7, and declaring h11 and certifi. The DB-level append-only guard (trigger or REVOKE) stays a listed risk.

### 2026-12-18 L4 PR4b: §5 security review (SECURITY OK @b00bb0fe, 0 blocking)

The dedicated Opus security review of PR4b (#2901, https://github.com/MLHaoChang/pypsa-eur/pull/2901#issuecomment-7852674447) found 7 items, none blocking. To close **before PR4c** wires anything:

1. (Medium) `live_fetch_ledger._row` stores `detail` and the other `**fields` unredacted; run them through the same redaction, ideally in PR4b1.
2. (Medium) The `text` param type is not in plan §3, and its value is stored in clear in `params_json`. Drop it, or get owner sign-off (the coordinator is asking), then HMAC it and show it on the confirmation card. `test_m_c` pins `params_json` verbatim and must change with that fix.
3. (Low) K1 checks CapEff only; it must also check CapPrm and CapAmb.
4. (Low) No DB-level append-only guard: add SQLite triggers, and a Postgres trigger or REVOKE.

Accepted as nits: (5) scoped IPv6 addresses; (6) Azure WireServer 168.63.129.16.
Accepted with stated risk: (7) issue 19, no netns/seccomp in the parser child, through PR4c for local and single-tenant use only; it must close before the switch is turned on for a hosted multi-tenant deployment.

### 2026-12-19 L4 PR4b2: plan GO conditions C1–C8 (GK B (106))

PR4b2 (`services/library/live_fetch_budget.py`, migration 0018) builds §10 and closes finding (4); finding (3) was already closed on master (`live_fetch_policy.k1_refusal` checks CapEff, CapPrm and CapAmb). GK B (106) gave the plan GO on these conditions:

- **C1:** a release row counts only with its reservation, so it leaves the window with it.
- **C2:** every hop that opened a socket releases its byte cap minus the bytes it received; its request counts in full. A hop refused before its reservation reserves nothing.
- **C3:** the host rate refuses with its own kind, `live_fetch_rate_limited`. The live-fetch error kinds get their manifest fragments with the tool in PR4c.
- **C4:** chat and turn rows are never pruned.
- **C5:** the T-BUD tests run on an alembic-migrated SQLite, so the append-only triggers are live; the 48 h DELETE boundary is tested.
- **C6:** the Postgres DDL has no CI coverage: a named risk.
- **C7:** mutants on `live_fetch_budget.py` and on the `live_fetch.py` call sites; T-BUD-05 runs 20 times.
- **C8:** an org refusal names when enough room frees for that hop.

PR4c still wires nothing until PR4b2 merges and finding (2) closes with the owner.

### 2026-12-19 L4 PR4b2: for PR4c, no-org fetches (Security and GK B (106) at #2942 review)

The budget refuses every reservation with no org id (`state_unreadable`), so a local-mode fetch with `org_id=None` is always refused. If PR4c wants local mode to fetch, it keys the budget on a server-side install key, never on anything the caller supplies. PR4b2 also leaves for PR4c: auditing a failed budget release (today only logged; it only over-counts), and the "budget left" read for the confirmation card.

### 2026-12-19 L4 PR4c: split, and PR4c1 plan GO conditions P1–P9 (GK B (106))

PR4c is split into three PRs (PR-SIZE-1; plan §12): PR4c1, the tool; PR4c2, admin routes and UI; PR4c3, the card UI and old→new. SCU05-TEXT lands in PR4c1's first commit and closes #2901 finding (2). Rulings: execution tier with a card in every mode, local mode stays refused, three PRs.

- **P1:** the approved card binds the host, template, canonical params or link_id, allowlist version and URL hash. Execution rebuilds the binding and refuses, audited, on any difference. Each part has its own killing case.
- **P2:**
  - The turn is the user-message turn.
  - The tool-call and turn ids come from the loop only.
  - The org is the project's org, and the user must be a member of it. Schema note: `org_memberships` is unique per user, so a user can't be in two orgs. The test is a user from another org.
- **P3:** a link_id is bound to (chat, user, org), single use, with a TTL, and is not bound to its turn. The store is in memory and fails closed, and the multi-worker consequence is documented.
- **P4:** the tool is not offered while a key is off, and the card refuses before showing.
- **P5:** document strings are fenced, the summary is fixed, the whole payload is capped, and delimiter and instruction cases run through the real dispatcher.
- **P6:** in PR4c1, `fetch_id` is only the audit attempt key. The parsed-values store lands in PR4c3 with its reader.
- **P7:** `Budget.left` is read-only, and the card says "as of".
- **P8:** the error-kind fragment holds only literal `error_kind` dicts. Run the manifest, fragment, inventory, parity and control-matrix checks at a trial merge.
- **P9:** mutants on the new modules and on each confirm.py and loop.py call site.
- PR4c2 and PR4c3 each send a plan first. PR4c2 needs an ACL/lock row and a gate test for every admin route.
- **Amendment (GK B (106)), on A1–A3:**
  - Hostile hrefs go through the child, parent and dispatcher path. None of them gets an id.
  - A link is bound to the allowlist version: an edit between issue and use refuses it, audited.
  - A whole allowlist is refused when any host's profile fails.
  - A host without a profile is refused before the card and before a socket opens.
  - A reused turn id fails closed. It can refuse wrongly, and the operator doc says so.
- LG-19 gap (C8, "fetched content is data", plan §9): T-INJ-04 (`test_live_fetch_tool.py:355`) and T-INJ-05 (`test_live_parse.py:208`) are covered; but no test shows that a fetched page's text cannot change the allowlist, a budget, a switch or the tool list. `test_live_fetch_tool.py:304` and `:324` cover the fence only. Add the "no widening" case in PR4c2 or PR4c3.

### 2026-12-19 L4 PR4c2: admin routes (GK B (108) plan GO, K1–K12)

- Routes under `/api/admin/live-fetch`: state, org key, kill switch (super-admin), host subset, org caps and the audit read. Each gets a lock-policy fragment, a `not_via_chat.d/` entry (`live_lookup_admin`) and a gate test. Error kinds: `live_fetch_admin_only`, `live_fetch_super_admin_only`, `live_fetch_no_org`, `live_fetch_settings_moved`, `live_fetch_cap_invalid`.
- Q1: switching off (org key off, suspend) commits even when its audit row fails, and says `audit_failed: true`. Every other change fails closed.
- Q2: the link store keeps each org's first 100 ids (`ORG_FLOOR`) safe from global eviction (PR4c1 follow-up 2).
- PR4c1 follow-up 1: `offered()` is false with no audit key.
- K12: the admin page (UX (57) plan GO, its points 1–6) and the route-parity fragment move to PR4c2b, after the backend lands.
- LG-19 "no widening" (above): PR4c2 takes it. `test_live_fetch_admin.py::test_a_fetched_page_cannot_widen_live_lookup` fetches a page whose text asks to turn live lookup on, add a host and raise the budget, and shows the switches, hosts, caps and tool list unchanged.
- Follow-ups (GK B (109) nits at #3002): a link the full store refuses is dropped from the result with no audit row of its own (availability only); a suspend writes its `changed` row with the super-admin's own org id (or none), so an org's audit read does not show another org's suspend. The Admin page should read the deployment state for that.
- Follow-up (Security nit at #3002): on a write that fails closed, any database error reads as `live_fetch_audit_failed`; a separate kind for a failed setting write would say more.
- Left: PR4c1 follow-ups 3 and 5; 4 goes to PR4c3. Admin settings are not shown in local mode (routes refused there).


### 2026-12-21 L4 PR4c2b: the Live lookup admin page (UX (57) plan GO 1–6, GK B (108) K9)

- Admin console nav item "Live lookup" after "Email settings" (`pages/admin/LiveFetchPage.tsx`, `liveFetchWords.ts`), with `api/admin.ts` calls for the six routes and the route-parity fragment (`limitations`, reason `admin`).
- The org switch turns off always and on only when the deployment is opted in, not suspended and has an audit key; a locked switch says why and who can change it. The suspend switch shows only with `can_suspend` and confirms with every org's name.
- Hosts by country name, operator beside each host; `stale_host_ids` disabled and labelled, dropped on the next save. Caps beside the deployment ceiling, whole-sentence errors, bytes in MiB (an untouched byte cap goes back as stored). Audit in words, "31 Oct, 14:05", "No live lookups yet.", paged by `before` + `before_id`.
- Loading and error-with-retry states, no selection while loading; 409 `live_fetch_settings_moved` reloads.
- UX (58) at #3015: the audit table leaves out the stored `detail` text ("old -> new" is raw). Follow-up: the audit route returns before and after fields for `changed` rows, and the page words them ("From the deployment's ceiling to 80 requests and 100 MiB a day.", "Turned on."). Times read "2026-12-20 14:05" (#1327); a vitest holds every backend decision and reason code to a word.
- Follow-up (GK B (110) at #3015): a super-admin with no org gets 409 `live_fetch_no_org` on `GET /api/admin/live-fetch`, so the page shows the error and the suspend switch is out of reach from the UI (the PUT `suspended` route itself takes no org).

### 2026-12-21 L4 PR4c3: split, and the PR4c3a plan GO conditions V1–V14 (GK B (111))

PR4c3 is split in two (PR-SIZE-1, GK B (111) GO A). PR4c3a (#3025) is the backend: the held values, `fetch_id` as the commercial apply's source, and the time from the fetch core (PR4c1 follow-up 4). PR4c3b is the two cards (UX (58) plan GO A with points 1–10), built on PR4c3a's result shape.

- **V1:** one fetch applies once. A preview only peeks at the held values. The apply takes them under the store lock at the write step, after the card check and the preflight. Every refusal keeps the values, and a save that refuses or raises puts them back.
- **V2:** every miss gives one byte-identical `live_fetch_values_gone` detail: unknown, expired, another chat, user, org or project, already applied, or no longer a member.
- **V3:** scope comes from server state only: chat, user and org, plus the project. An entry cannot be used in another project of the same org. A missing id that was turned into the text "None" is no scope (Security at #3025).
- **V4:**
  - The HTTP route with a `fetch_id` and no chat refuses as gone.
  - Both sources, or neither, refuses on both paths: on HTTP as a pydantic 422 with `type: invalid_edit_value`, on the chat path as the literal `error_kind`.
- **V5:** the number is read again from the held quote. It must be the value's own item and period, in its unit, with a value equal to the parser's, or the call refuses with `live_fetch_values_disagree`.
- **V6:** `fetched_at` and the held host come from the attempt's last `allowed` ledger row. Without that row, the time is null and nothing is held. A time without a zone is read as UTC, because SQLite drops the zone and the ledger writes only UTC.
- **V7:** the bounds and `ORG_FLOOR` are those of the link store. Each entry holds at most 50 values and 300-character quotes.
- **V8:** the path is stored redacted, with the query hashed, never raw.
- **V9:** the edit card's digest binds the `fetch_id` and the sha256.
- **V10:** the receipt reads back the same way as for an upload.
- **V11:** error kinds are literal dicts.
- **V12:** both docs are updated, and the mutant survivors are listed in the PR.
- **V13:** the result's `values_total` and `refused_total` count before the size cap, pinned with literal values in the tests.
- **V14:** the tool text claims only what the payload carries.

Left for PR4c3b:
- UX (58) points 1–10.
- GK B (111) at #3025: the fetched-values card shows the final host from the held entry.

Owner question, sent to the coordinator: ct/kWh values cannot be applied, because the commercial tariff units have no minor currency.

### 2026-12-22 L4 PR4c3b: the final host (GK B (112) GO A, H1–H5)

The result's `source` gains `final_host`; the cards are PR4c3b's UI (UX (58) points 1–10). V1–V14 still apply.

- **H1:** `source.final_host` is the host of the last `allowed` ledger row for this fetch_id: the row the held entry records, never document text. A redirect fixture shows it differs from `source.host`, equals the held entry's host, and is null when `_fetched_at` is None.
- **H2:** with no final host the card never shows the profile host as the values' source; it says nothing was fetched or held (vitest).
- **H3:** "Operator · final_host", plus "Asked: <profile host>" only when they differ; each branch has a vitest case, and the values come from the result payload, never a second fetch.
- **H4:** the host is plain text (no link, no innerHTML); a long IDN or punycode host keeps the layout (test case).
- **H5:** the tool description names final_host because the payload carries it (V14). At the trial merge run test_tool_error_kind_manifest, ChatPanel.manifest, smoke assistant_inventory --check and tsc.
