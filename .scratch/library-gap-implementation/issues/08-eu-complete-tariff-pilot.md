<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-08: Add one complete representable European tariff pilot

Status: in-progress (PR for the Liander 2026 MS pilot; eligibility enforcement is follow-up 08a-tariff-eligibility-preflight.md)
Type: research-and-implementation
Priority: P1
Group: R3
Blocked by: 01, 02, 03
Model tier: sonnet
Size: M
Gated: yes
Review: GK B
Baseline: reconciled against master `2352fe91` on 2026-12-18; first written at `aba252d2`. Ticket numbers in Blocked by name files in this folder (`01` = LG-01).

## Reconciliation with master (2026-12-18)

OPEN. `common_items/tariff/` still holds only the two partial TenneT items; the weighted monthly peak is still "not modelled". Tariff currency stamping (#1259–#1350) is done and is reused, not rebuilt.

Every native and test anchor below resolves on `2352fe91`.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C2 Money year.** Desk research can start now. Admitting or applying a monetary value needs LG-02 merged; it is (#747), so `02` is listed under Blocked by and is satisfied. A value with no money year says why in the ticket's delivery record.
- **C3 Pins.** Never repin a saved project, template or study except through LG-02's coordinated change (#747, done); any later repin is its own GK-reviewed ticket. Each new pack or regional version is a new immutable version; old versions keep their hashes byte for byte. LG-02-01 (a saved project pinned to an old pack keeps its values and hash) and LG-03-01 are mandatory regressions in every PR that touches a pack.
- **C4 Sources.** Every admitted value cites an exact edition/revision, its hash, and a row or cell. #491/#524 IDs enter only as aliases in the LG-01 register; those branches are never merged. A source with no rights record or no native consumer stays research-only (LG-01-03).
- **C5 Plan gate.** This ticket edits tariff engine and commercial models (`services/commercial/tariff_engine.py`, `models/commercial.py`). Send the reviewer a plan with an exact file allowlist and get a GO before writing code. GK's plan OK on #713 covers only the backlog and its order.
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.

## Observed gap (as of aba252d2)

Two TenneT items are partial because weighted monthly peaks are unsupported. No complete new EU schedule may inherit a misleading total.

## Research assignment

Which official schedule for one operator/customer class can the current tariff engine represent completely, and what remains excluded?

Candidate starting points, not import approval:

- Official regulator/DSO/TSO schedule selected through existing EU-C source register and terms; exact edition/eligibility required.
- Existing ACM/TenneT EU-C09 and Danish DataHub candidates; successful official resource access/rights must be recorded, not inferred.

Apply [the source protocol](../research-protocol.md). Deliver a field/source map, exact resource/rights evidence, bounded permitted fixture or extraction recipe, independent numerical/time/identity oracle, and a GO/NEEDS INFO/NO GO record for a specified consumer. Do not mark a candidate verified from a landing page. Desk research can prepare before dependencies; implementation completion needs all listed dependencies and any ticket-specific gates.

## Native anchors and bounded scope

- `pypsa-gui/backend/services/library/common_items/tariff`
- `pypsa-gui/backend/services/library/common.py`
- `pypsa-gui/backend/services/commercial/tariff_engine.py`
- `pypsa-gui/backend/models/commercial.py`
- `pypsa-gui/backend/tests/test_library_common_tariff.py`

These are inspected anchors, not permission to rewrite whole directories. Before code, record an exact file allowlist including relevant tests, permitted new reference/fixture files and one release fragment. If a new route, item kind, engine, migration or out-of-scope path is needed, return a scope amendment for review. Check the outsourced register and open PR overlaps first.

## Implementation steps after admission and required plan gates

1. Select one schedule only after enumerating voltage/customer class, taxes, effective dates, energy/demand/contracted charges, holidays/TOU, reactive charges, export rules and TSO charges already included in DSO rates.
2. Build a pure offline extraction/normalization adapter into the existing tariff item schema and a per-field source manifest. If unsupported weighted-peak/ratchet/fractional-band clauses apply, choose another fully representable pilot or preserve partial status; no engine expansion hidden in data work.
3. Publish the permitted record to the allowed scope, show eligibility/missing clauses in the existing commercial editor, and run independent month and annual bill calculations using fixed dispatch.

## Planned acceptance tests — write first

| ID | Trigger | Required observation |
|---|---|---|
| LG-08-01 | Bill a fixed trace under the selected complete schedule. | Independent line-item and monthly/annual arithmetic match including eligible taxes. |
| LG-08-02 | A DSO price includes a TSO component already. | It is counted once; no duplicate upstream network fee. |
| LG-08-03 | Use an ineligible voltage class or expired schedule. | Selection/use refuses or requires an explicit eligible choice. |
| LG-08-04 | Inspect an existing TenneT partial item. | Its unsupported weighted-peak flags remain and total stays None. |
| LG-08-05 | A selected schedule has unsupported holidays/00:30 band/ratchet. | It cannot be labelled a complete bill; reason and excluded components persist in export. |

Regression anchors (locate renamed/equivalent tests during the current-master audit; do not invent execution):

- `test_library_common_tariff.py`
- `test_tariff_engine_core.py`
- `test_tariff_engine_demand.py`
- `test_settlement_inputs.py`
- `test_lp_tariff_capacity.py`

## Stop conditions and handoff

Exact licence and native full-representability evidence are prerequisites. Conditional minute boundaries belong to ticket 10; weighted monthly peak support needs a separate reviewed engine brief.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.

## Delivery record (2026-12-19)

Owner decisions LG08-PILOT (D) and LG08-LIANDER (A). Pilot: Liander 2026, MS (1-20 kV), contracted above 136 kW and up to 2,000 kW (`nl-liander-2026-ms`, ACM tarievenblad sheet `2a Tarieven` rows 58-61). Energinet at 132/150 kV and the Danish DSO time-of-use candidate were rejected as not completely representable (`research/lg08-eu-tariff-pilot.md`). LG-08-01, -02, -04 and -05 executed in `test_library_common_tariff.py`; LG-08-03's expired-schedule half is the existing preflight behaviour and its eligibility half moves to `08a-tariff-eligibility-preflight.md` (GK B (105) T6). "Complete" means the network-tariff bill only: energy tax, VAT, metering and the connection service are excluded and stated in the item.
