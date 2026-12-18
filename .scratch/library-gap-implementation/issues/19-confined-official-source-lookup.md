<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-19: Audit and close only missing official-source lookup controls

Status: ready-for-agent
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
