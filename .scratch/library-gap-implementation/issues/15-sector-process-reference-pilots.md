<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-15: Map mining, ammonia, hydrogen and DC process data to existing example consumers

Status: needs-info; partly done (#2934), checked 2026-12-30; left: The field gap map and ammonia check landed, but the hydrogen/ammonia reference pilot still lacks a cleared data source and the mining and data-centre research is not done.
Type: research-and-implementation
Priority: P2
Group: R5
Blocked by: 01, 02, 07
Model tier: sonnet
Size: M
Gated: yes
Review: GK B
Baseline: reconciled against master `2352fe91` on 2026-12-18; first written at `aba252d2`. Ticket numbers in Blocked by name files in this folder (`01` = LG-01).

## Reconciliation with master (2026-12-18)

OPEN. grid-to-process 01–29 are done but are template/engine work. New DC cost/architecture rows (`dc-arch-*`, `dc-business-case`) are assumed with ranges. No per-sector field-gap map, no sourced H2/NH3 pilot.

Every native and test anchor below resolves on `2352fe91`.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C2 Money year.** Desk research can start now. Admitting or applying a monetary value needs LG-02 merged; it is (#747), so `02` is listed under Blocked by and is satisfied. A value with no money year says why in the ticket's delivery record.
- **C3 Pins.** Never repin a saved project, template or study except through LG-02's coordinated change (#747, done); any later repin is its own GK-reviewed ticket. Each new pack or regional version is a new immutable version; old versions keep their hashes byte for byte. LG-02-01 (a saved project pinned to an old pack keeps its values and hash) and LG-03-01 are mandatory regressions in every PR that touches a pack.
- **C4 Sources.** Every admitted value cites an exact edition/revision, its hash, and a row or cell. #491/#524 IDs enter only as aliases in the LG-01 register; those branches are never merged. A source with no rights record or no native consumer stays research-only (LG-01-03).
- **C5 Plan gate.** This ticket edits energy-hub templates and process costs (`project_templates/eh_*.py`). Send the reviewer a plan with an exact file allowlist and get a GO before writing code. GK's plan OK on #713 covers only the backlog and its order.
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.

## Observed gap (as of aba252d2)

Generic energy models need explicit process/product boundaries; public typical values cannot supply every site recipe or operating/control constraint.

## Research assignment

For the actual shipped H2/NH3/DC examples and future mining scope, which process inputs/outputs, specific consumption and operating constraints are native and evidenced?

Candidate starting points, not import approval:

- DEA renewable fuels/industrial-heat catalogues and exact source cells already mapped in the EU package.
- Official plant/OEM/peer-reviewed primary process evidence for selected mining and data-centre conditions; customer inputs remain org scoped.

Apply [the source protocol](../research-protocol.md). Deliver a field/source map, exact resource/rights evidence, bounded permitted fixture or extraction recipe, independent numerical/time/identity oracle, and a GO/NEEDS INFO/NO GO record for a specified consumer. Do not mark a candidate verified from a landing page. Desk research can prepare before dependencies; implementation completion needs all listed dependencies and any ticket-specific gates.

## Native anchors and bounded scope

- `pypsa-gui/backend/project_templates/eh_ammonia.py`
- `pypsa-gui/backend/project_templates/eh_templates.py`
- `pypsa-gui/backend/project_templates/eh_staged_hubs.py`
- `pypsa-gui/backend/services/library/reference_catalogue.py`

These are inspected anchors, not permission to rewrite whole directories. Before code, record an exact file allowlist including relevant tests, permitted new reference/fixture files and one release fragment. If a new route, item kind, engine, migration or out-of-scope path is needed, return a scope amendment for review. Check the outsourced register and open PR overlaps first.

## Implementation steps after admission and required plan gates

1. Produce a per-sector field-gap map covering product units/purity, input carriers, auxiliary power/heat/water, conversion yield, min-load/ramp/start-up boundaries, planned maintenance and costs. Distinguish actual implemented fields from planned process detail or dynamics.
2. Choose one source-compatible H2/NH3 reference pilot, using the current template/native reference path; keep mining/DC workload data as labelled research until a demonstrated consumer exists. Do not duplicate existing template work or invent a generic process_recipe kind.
3. Validate a small mass/energy and capacity-year balance. Binding a process to a future 3D building depends on #711 runtime and explicit existing process identity; publishing a recipe cannot create that binding or electrical topology.

## Planned acceptance tests — write first

| ID | Trigger | Required observation |
|---|---|---|
| LG-15-01 | One process makes a stated tonnes/day output from multiple carriers. | Independent unit and mass/energy balance is explicit and agrees within justified tolerances. |
| LG-15-02 | A source provides specific energy but not minimum-load or restart constraints. | Only supported energy fields are available; control limits remain unknown. |
| LG-15-03 | A staged template changes production between periods. | Period duration and capacity-year/product units remain consistent; no duplicated total. |
| LG-15-04 | Mining commodity/ore grade differs from a published case. | No automatic generic recipe or transferable performance claim. |
| LG-15-05 | Request process-to-building linkage before #711 runtime exists. | Unavailable capability is explained; no fabricated scene or physical/electrical link. |

Regression anchors (locate renamed/equivalent tests during the current-master audit; do not invent execution):

- `test_library_defaults_pack_ammonia.py`
- `test_energy_hub_templates.py`
- `test_energy_hub_template_staged.py`
- `test_eh_site_template.py`

## Stop conditions and handoff

Capacity/process engine changes need a separate reviewed plan. Public reference data does not substitute for a site flowsheet, production guarantee or control recipe.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.

## Delivery record (2026-12-19, session for LG-15, base `cf5e8a0b`)

Decision: H2/NH3 pilot **NEEDS INFO**. Blocking: no cleared source for H2 per t, Haber-Bosch electricity or NH3 energy content (only `haber-bosch.investment.*` are cleared). Owner question LG01-R1 (option B: clear the DEA-FUELS efficiency/input cells) sent to the coordinator; coordinator chose option A for this PR. No value admitted; no template, pack, pin or register change (before/after template output byte-identical, pinned in the new test).

Delivered: [field-gap map](../research/15-sector-process-field-gap-map.md) and `pypsa-gui/backend/tests/test_lg15_ammonia_process_balance.py` (LG-15-01, -02, -03 met on the shipped numbers; LG-15-04 not exercised; LG-15-05 not met as written, follow-up and verbatim test in the map). Mining and DC stay research. Money year: no monetary value admitted (C2). Software tests do not establish independent domain calibration.
