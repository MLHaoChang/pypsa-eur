<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-05: Replace supported grid-equipment assumptions and resolve the H2 voltage-pair gap

Status: ready-for-agent
Type: research-and-implementation
Priority: P1
Group: R1
Blocked by: 01
Model tier: opus
Size: M
Gated: yes
Review: GK A
Baseline: reconciled against master `2352fe91` on 2026-12-18; first written at `aba252d2`. Ticket numbers in Blocked by name files in this folder (`01` = LG-01).

## Reconciliation with master (2026-12-18)

PARTLY. The H2 220/110 kV gap is closed: five cited transformers (#1173, `.scratch/campus-library-gaps/issues/01`) with OPTCL loss split (#1500, issue 03). Gap: in `gridspine/templates/data/campus_assets.yaml` all 34 transformer vk values, all 12 cable `r_ohm_per_km` values and every STATCOM field (9 units) are still `source: assumed`. Step 2 and LG-05-03 (H2 voltage pair) are done; the rest stands.

Every native and test anchor below resolves on `2352fe91`.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C3 Pins.** Never repin a saved project, template or study except through a coordinated change like #747. Each new pack or regional version is a new immutable version; old versions keep their hashes byte for byte. LG-02-01 (a saved project pinned to an old pack keeps its values and hash) and LG-03-01 are mandatory regressions in every PR that touches a pack.
- **C4 Sources.** Every admitted value cites an exact edition/revision, its hash, and a row or cell. #491/#524 IDs enter only as aliases in the LG-01 register; those branches are never merged. A source with no rights record or no native consumer stays research-only (LG-01-03).
- **C5 Plan gate.** This ticket edits engine code (finance, adequacy, IC, gridspine, tariff engine or the library schema). Send the reviewer a plan with an exact file allowlist and get a GO before writing code. GK's plan OK on #713 covers only the backlog and its order.
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.

## Observed gap (as of aba252d2)

All 29 transformer vk values and 12 cable resistance entries are assumed; all nine STATCOM CapEx/O&M/lifetime entries are assumed. H2 MILP lacks a 220/110 kV option.

## Research assignment

Can exact technical records support the consumed voltage classes and bases, and is 220/110 kV in scope for this campus tool?

Candidate starting points, not import approval:

- Exact OEM/test/utility records for model, voltage, frequency, MVA/Mvar, impedance, losses and cable installation basis. DOE CCMS distribution efficiency data is not a blanket HV catalogue.
- Existing .scratch/campus-library-gaps/issues/01-h2-hub-220-110kv-transformer.md is canonical for the voltage gap.

Apply [the source protocol](../research-protocol.md). Deliver a field/source map, exact resource/rights evidence, bounded permitted fixture or extraction recipe, independent numerical/time/identity oracle, and a GO/NEEDS INFO/NO GO record for a specified consumer. Do not mark a candidate verified from a landing page. Desk research can prepare before dependencies; implementation completion needs all listed dependencies and any ticket-specific gates.

## Native anchors and bounded scope

- `.scratch/campus-library-gaps/issues/01-h2-hub-220-110kv-transformer.md`
- `gridspine/templates/data/campus_assets.yaml`
- `gridspine/templates/campus_assets.py`
- `gridspine/static/campus_invest.py`
- `gridspine/static/campus_milp.py`
- `tests/gridspine/test_campus_assets_reference.py`
- `tests/gridspine/test_campus_milp.py`

These are inspected anchors, not permission to rewrite whole directories. Before code, record an exact file allowlist including relevant tests, permitted new reference/fixture files and one release fragment. If a new route, item kind, engine, migration or out-of-scope path is needed, return a scope amendment for review. Check the outsourced register and open PR overlaps first.

## Implementation steps after admission and required plan gates

1. Select the most-used compatible transformer/cable subset. Build per-field source/assumption records: nameplate MVA/voltage/frequency/base, positive/zero sequence only when known, losses/load/temp, conductor and installation/ampacity conditions.
2. Obtain the engine scope/plan decision for H2 220/110 kV. Add cited compatible entries if supportable; otherwise make the MILP unresolved outcome as explicit as least-cost rather than guessing a unit. Keep this fix separate from broader data additions if its engine files overlap.
3. Validate existing schema and per-unit conversion path; replace only supported fields, preserving assumption tags on unknown technical/cost fields. Leave STATCOM economics unavailable/assumed if exact public evidence is insufficient.

## Planned acceptance tests — write first

| ID | Trigger | Required observation |
|---|---|---|
| LG-05-01 | Convert an impedance from a stated rated MVA/kV base. | Independent base-conversion oracle matches; an unknown base is refused. |
| LG-05-02 | Use 50 Hz versus 60 Hz or a cable at an incompatible installation temperature. | No silent reuse of incompatible technical ratings. |
| LG-05-03 | Run the H2 example investment selection with no compatible voltage pair. | A reviewed explicit unresolved outcome, never a substituted voltage or fabricated transformer. |
| LG-05-04 | A cited cost has no test evidence for losses/impedance. | Only cost provenance improves; technical assumptions stay flagged. |
| LG-05-05 | A compatible subset is applied and a small campus case is evaluated. | Native loading/loss behavior agrees with an independent small electrical calculation; no grid-code certification claim. |

Regression anchors (locate renamed/equivalent tests during the current-master audit; do not invent execution):

- `tests/gridspine/test_campus_assets.py`
- `tests/gridspine/test_campus_assets_reference.py`
- `tests/gridspine/test_campus_invest.py`
- `tests/gridspine/test_campus_milp.py`

## Stop conditions and handoff

Engine changes require plan review. No vendor product import with guessed electrical fields; owner scope determines H2 fix. Existing assumed records are not silently declared calibrated.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.
