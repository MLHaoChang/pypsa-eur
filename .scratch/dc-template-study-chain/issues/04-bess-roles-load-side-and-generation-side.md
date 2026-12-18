<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04 BESS roles: load-side and generation-side

Status: done
Model: claude-opus-5-5
Model tier: opus
Review: GK A + UX
Blocked by: none
Size: M
Wave: W1
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

An `eh_bess_role` attribute (load-side smoothing / ride-through, generation-side shifting / reserve, or both) on the DC template's storage. It sets which constraints apply: load-side units take the smoothing schedule (07), generation-side units take reserve and shifting. The template splits its BESS into two units.

## Acceptance

- Each role's constraints are tested
- A unit with no role is a readiness gap with a fix link
- The split preserves today's results within a tolerance on the default template

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`project_templates/eh_templates.py`, `services/solver/split_storage.py`, `services/solver/operating_reserve.py`, `harness/workflows/profiles/eh_datacenter/input_gate.md`

## Surfaces

- Guided: One sentence per role on the step-1 card
- Expert: Role column in the storage table

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

GK A (44) plan GO, 2026-12-04, conditions recorded verbatim:

Q1: (a). An hourly LP cannot represent sub-hourly ride-through, so pinning the load-side unit's hourly net to the 07 schedule (0 until 07 lands) is honest. It removes supply, so it is the conservative direction for adequacy. Condition: it is disclosed as a ledger row "load-side BESS: no hourly discharge credited (ride-through is sub-hourly; issue 07)", and if mc.py credits storage outside the LP, it applies the same role rule (C5).
Q2: (a). Keep bess_new as generation side and add bess_smoothing_new. That avoids churn with #2341, which moves the same tests.

C1. Default byte-identity: unset role = {reserve, shifting}. Every non-DC template, and any network without the column, solves to the same objective and the same `_network_input_fingerprint` as master, pinned as literals. The DC templates' before/after (single period 37,538,332.182; staged 455,703,702.708) goes in the PR body. If #2341 merges first and moves the staged pin, re-derive from master at that point.
C2. eh_bess_role and storage_units_t.eh_smoothing_mw change the LP, so both enter `_network_input_fingerprint`. Test that changing either moves it. If the fingerprint skips eh_* columns today, say so and add these two explicitly.
C3. Vocabulary fails closed: coerce_eh_value refuses an unknown role by name, with its own EH_BESS_ROLES check (not EH_LINK_ROLES). A role on a non-battery StorageUnit (e.g. hydro, by carrier or max_hours semantics) is refused or flagged by name; say which. Test each.
C4. The smoothing row: exactly one row per snapshot for load_side-only units, p_dispatch − p_store = s(t), with s from eh_smoothing_mw. A missing series means 0, and a series with NaN, wrong length or mismatched snapshots is refused by name. `both` and generation_side get no row. Test on the 3-snapshot toy with literal dispatch, with and without a series.
C5. Reserve: operating_reserve.assets() counts a StorageUnit only when its set contains reserve. Test that a load-side unit drops out of the reserve row and that the result changes by a literal. If mc.py or any adequacy engine credits storage, it uses the same `constraint_sets(role)` (one function), with a test.
C6. Layouts: migrate_storage_unit carries the role onto the Store. A load_side unit in the Store+Link layout gets the equivalent smoothing row on its Link pair, or is flagged by name as "role not enforced in this layout"; never silently unconstrained. Test both layouts.
C7. Template: ups_battery is load_side, bess_new generation_side, and bess_smoothing_new load_side and extendable, with the same pack price and efficiencies, max_hours 1 and p_nom_max 30. Native template byte-identity changes only the files this touches, listed in the PR body. The staged variant tags bess_new_{y} and adds the smoothing unit once.
C8. Readiness: `bess_roles` lists battery units on electrical buses with role or null, and `missing` lists the nulls. When the gate fills a role from the template convention, the role is recorded as assumed at write (GK A (41)), never inferred at read.
C9. Before the OK: mp-code-review against issue 04, and scripts/coord/mutants.py on bess_roles.py and the operating_reserve, eh_columns and split_storage diffs, with survivors argued. Required kills: the unset-role default set, reserve membership, the row's sign (dispatch − store), the missing-series → 0 path, and the migration carry.

Tests pin literals, never the module's own constants.

UX 40 (session_01G7qCujXWiJZHRFQaxu5MoJ), plan GO with conditions, verbatim:

1. The placement is accepted: a fifth row "Battery roles" in the Site card's readiness rows, same ✓/! and Term pattern; Expert Storage tab "Role" column plus the StorageUnit properties select.
2. Guided needs a manual fix path, not only the assistant. "Fix with the assistant" is off with no API key, which would leave a gap the user can't close. Add a "Set roles >" link on the gap row that opens the battery's real role field: its Guided home through openFlowTargetInPlace with withReturn, so Back names the Site card. It goes on the row's own line (#1193). Keep the DelegateButton beside it.
3. A gap only if the study needs it. If an unset role makes a stage refuse or guess, keep it as a gap and say so in the row ("2 batteries without a role: the study cannot place them"). If the engine falls back to a default instead, show that default with the shared Assumed chip, not a "!" gap. Tell me which it is in the PR.
4. No em dash joining clauses (rule: colon or two sentences). Use one word per concept and no hyphen mix. For example:
   - "Load side: UPS battery, Smoothing battery. They smooth the load and ride through outages."
   - "Generation side: New battery. It shifts energy and holds reserve."
   - "Both sides: …"
   Group by role, with names comma-separated inside one field. Use plain display names (assetLabel or display_name), never component ids. Fold after 5 names with "(N more)".
5. One word map for the roles, shared by the Guided row, the Expert column and the properties select. Options: "Load side (smoothing, ride-through)", "Generation side (shifting, reserve)", "Both sides", "Not set". Add a parity test so they never drift.
6. siteFixText('bess_role', n): the assistant's confirmation card shows the proposed roles in those same words, with no raw attribute name (eh_bess_role) and no tool ids (#1352).
7. Light and dark .small shots: the Site card row with no gap and with a gap, showing the link; the Expert Storage table column; and the properties-card select. Use the real API with route mocks.

UX 40 ruling on item 3: I accept the issue's acceptance criterion, so an unset role stays a "!" gap, provided the row states the default as text. For example: "2 batteries without a role: treated as generation side. Set roles >". The "!" is justified because the default may be wrong for a UPS battery. Don't also add an Assumed chip on that row, since that would show the state twice.
