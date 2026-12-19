<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-05: Replace supported grid-equipment assumptions and resolve the H2 voltage-pair gap

Status: done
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

PARTLY. The H2 220/110 kV gap is closed: five cited transformers (#1173, `.scratch/campus-library-gaps/issues/01`) with the OPTCL loss split (#1500, issue 03); those losses are only partly cited. Everything else electrical is still open. In `gridspine/templates/data/campus_assets.yaml` (490 `source: assumed` fields, 190 `source: literature`), only cost, O&M and lifetime fields are cited. Every electrical field is `source: assumed`:

| Class (count) | Assumed electrical fields |
|---|---|
| Transformers (34) | hv_kv, lv_kv, s_mva, vk_percent, vkr_percent, pfe_kw, i0_percent |
| Cables (12) | vn_kv, cross_section_mm2, r_ohm_per_km, x_ohm_per_km, c_nf_per_km, max_i_ka |
| Capacitor banks (9) | vn_kv, q_mvar, steps |
| Shunt reactors (9) | vn_kv, q_mvar |
| Switchgear (13) | vn_kv, ik_rated_ka, ip_rated_ka |
| STATCOMs (9) | every field, cost included |

Scope of this ticket: the whole field map above. Step 1 still picks the most-used compatible subset for the first PR; each later PR takes the next class, and the delivery record names the classes left. Switchgear ratings follow G05-3. Step 2 and LG-05-03 (H2 voltage pair) are done.

Every native and test anchor below resolves on `2352fe91`.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C2 Money year.** Desk research can start now. Admitting or applying a monetary value needs LG-02 merged; it is (#747), so `02` is listed under Blocked by and is satisfied. LG-05 touches STATCOM `capex_eur`. A value with no money year says why in the ticket's delivery record.
- **C3 Pins.** Never repin a saved project, template or study except through LG-02's coordinated change (#747, done); any later repin is its own GK-reviewed ticket. Each new pack or regional version is a new immutable version; old versions keep their hashes byte for byte. LG-02-01 (a saved project pinned to an old pack keeps its values and hash) and LG-03-01 are mandatory regressions in every PR that touches a pack.
- **C4 Sources.** Every admitted value cites an exact edition/revision, its hash, and a row or cell. #491/#524 IDs enter only as aliases in the LG-01 register; those branches are never merged. A source with no rights record or no native consumer stays research-only (LG-01-03).
- **C5 Plan gate.** This ticket edits gridspine campus asset library and investment selection (`campus_assets.yaml`, `campus_invest.py`, `campus_milp.py`). Send the reviewer a plan with an exact file allowlist and get a GO before writing code. GK's plan OK on #713 covers only the backlog and its order.
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.


GK A's conditions on #2861 (comment 7831814272), verbatim:

- **G05-1 Base and tap.** Each impedance or loss value records its MVA base, its voltage base and tap position, and its frequency. vkr and pfe/i0 are on the same rated base as vk. LG-05-01 refuses a missing base.
- **G05-2 Cable conditions.** R states the conductor temperature and AC/DC (20 °C DC vs 90 °C AC). X and C state the laying geometry (trefoil or flat, spacing, bonding). max_i states the installation basis (depth, soil thermal resistivity, ambient, grouping). A value from a different basis is not reused silently (LG-05-02).
- **G05-3 Switchgear.** ip/Ik follows the rated peak factor (2.5 at 50 Hz, 2.6 at 60 Hz, IEC 62271-1), and rated values come from the standard series. These are standards-cited ratings, so either admit them as such with the edition cited, or state that they are out of scope. Never leave them silently assumed.
- **G05-4 Pins.** A replaced electrical value moves short-circuit, SCR and loading results. It ships as a new asset-library version (C3), with a byte-identity test that a saved project and the GK A2 strength and 60909 pins keep their values on the old version.

## Observed gap (as of aba252d2; superseded)

Superseded by the reconciliation above: master now has 34 transformers and a cited 220/110 kV option. Kept as the historical record.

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

## Delivery record

PR1 (branch `claude/lg05-grid-technical-sources`, from master `8628de3d`): research and tests only. No engine, schema, YAML or pack bytes change, and the library sha256 stays `2608e39b…`.

- Result: no electrical field could be replaced under LG01-R1 and C4. The per-class GO/NEEDS INFO/NO GO record is [research/lg05-grid-technical-sources.md](../research/lg05-grid-technical-sources.md).
- Executed: LG-05-04, and the frequency half of LG-05-02, plus the G05-3 rating check and the cable-R known-gap guard, in `tests/gridspine/test_campus_assets_lg05.py`. These are characterisation tests, so they passed on first run; a `PEAK_FACTOR[60] = 2.5` mutant fails the 60 Hz judgement test. The cable-temperature half of LG-05-02 is open (B2).
- Still planned: LG-05-01 and LG-05-05 (no value admitted). LG-05-03 was done by #1173 and #1500.
- C2: no money value was touched. STATCOM capex stays assumed, with no public evidence.
- Classes left: cable R basis and conversion (next PR, GK A plan first), then transformers and cable x/c/max_i (waiting on the owner's SimBench ODbL answer), then STATCOMs.

PR2 (branch `claude/lg05-cable-r-operating-basis`, from master `8c8610df`): the cable resistance basis (GK A B2). GK A (61) gave a plan GO with conditions R1–R10.

- Library: each of the 12 cables keeps r_ohm_per_km (IEC 60228 Al, 20 °C DC; still `assumed`) and gains `r_basis: dc20_al`. The new sha256 is `90b351e9…f67`. Defaults pack 2026-12-19 pins it; its rows are 2026-12-18's. Old versions keep their bytes.
- Engine: `gridspine/static/cable_r.py`. Load flow, losses and the voltage-drop check use R20 × (1 + 0.00403 × 70) × (1 + ys). Every IEC 60909 path, the harmonic scan, and the DGS and sequence exports read R20, as `cable_r.fault_basis` / `line_r20` direct. A campus cable without r_basis is unchanged.
- Source: NBS Handbook 109 (1972), Table 1, α20 = 0.00403/°C, sha256 `7a4610fd…02bd`. A US federal work; the owner's clearance is asked under LG01-R1 (R1).
- Not modelled: the proximity effect (no core geometry; about 1–1.5 % at 400 mm²) and a load-dependent temperature (90 °C fixed, an upper bound at light load).
- Executed: the cable-temperature half of LG-05-02 (`tests/gridspine/test_cable_r_lg05.py`).

Closure (2026-12-19, coordinator v95): PR2 merged #2911 `529ff9fb`. The remaining classes (transformers, cable x/c/max_i, STATCOMs) stay `assumed`: no admissible source after owner decision LG05-SIMBENCH = (a), and research/lg05-grid-technical-sources.md records NO GO for IEC 60076-5 / EU 548/2014 (bounds, not values), pandapower types (no data rights) and STATCOMs (no public licensed record); switchgear ratings stay out of scope (G05-3). LG-05-01 and LG-05-05 were not executed for that reason. Nothing is declared calibrated. Follow-up: [05b](05b-dgs-export-library-cable-with-harmonic-filter-test.md).

## Stop conditions and handoff

Engine changes require plan review. No vendor product import with guessed electrical fields; owner scope determines H2 fix. Existing assumed records are not silently declared calibrated.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.

## Comments

- 2026-12-18 15:02Z, GK A (60), plan GO on option B (tests and record only; no engine, schema, YAML or pack bytes):
  - B1: LG-05-02 is proven by behaviour (60 Hz judgement with 2.5·ik < ip ≤ 2.6·ik; changing the stored ip_rated_ka leaves the result byte-equal). Grep is only a second assert.
  - B2: cable R is a known defect, not a pinned basis (see below).
  - B3: G05-3 "out of scope" is recorded in the research note with its reason. The test asserts ik ∈ R10 {25, 31.5, 40} and ip = 2.5·ik exactly.
  - B4: every electrical field stays `assumed`, and the literature counts are pinned as literals.
  - B5: the SimBench ODbL question goes to the owner through the coordinator (sent 2026-12-18).
- Open GK A defect (B2): load flow and losses use `r_ohm_per_km`, the IEC 60228 DC resistance at 20 °C, as the operating AC resistance. Aluminium at 90 °C is about 1.28 times that before skin effect, so cable losses are about 22 % low. Voltage drop is low by less (only its R·P term changes). Builder's correction of the B2 "20–30 % for losses and voltage drop": the short-circuit paths use the same R, and 20 °C is the IEC 60909 maximum-Ik basis, so the conversion must not raise R there. The guard is `test_cable_r_is_still_the_iec60228_dc20_value_known_gap`. The follow-up PR converts it, and its plan goes to GK A next, before transformers.
- 2026-12-18 22:17Z, GK A (61), PR2 plan GO with R1–R10: Q1 (a), no proximity effect, gap recorded; Q2 (a), fixed 90 °C, disclosed (R3); Q3 (a), unless a producer can emit a mixed set (R7). The invest step can, so the aggregate carries both sums (`r_operating_ohm_per_km`).
- 2026-12-18, PR2 builder: owner clearance for NBS Handbook 109 asked through the coordinator (R1).
- 2026-12-18, PR2 builder, deviation from R5 for GK A to confirm: the `.seq` zero sequence and the EMT `cables.csv` carry the 20 °C value, not the load-flow R. They are fault and EMT data; the `.seq` matches `island_sc_seq`, and the EMT sheet is the campus file as written. Each pack names its basis.
- 2026-12-18 23:04Z, GK A (61), R5 ruling: option (a) accepted. RAW positive sequence = 90 °C operating R; `.seq` R0 and EMT `cables.csv` = 20 °C. The manifest/README sentence states the split: "RAW R is the load-flow basis (90 °C operating, assumed), not the IEC 60909 max-Ik basis; .seq R0 and the EMT cable data are at 20 °C". Condition: the EMT note claims no temperature or frequency correction by the EMT tool unless a public source shows it; it says only "R at 20 °C DC (IEC 60228), no temperature or skin correction applied". Each format's note is pinned with a literal. The DGS clause's "PowerFactory applies its own temperature correction" is withdrawn: DGS writes r20, used as written, with a reworded note.
- GK A (61) conditions R1–R10, word for word as sent (22:17Z):

  > GK A (61) plan verdict on LG-05 PR2 (cable R basis): GO, conditions R1–R10. Q1 = (a): no proximity effect; record the gap with its about 1–1.5 % bound at 400 mm². Q2 = (a): a fixed 90 °C, as GK A (60) set it, with R3. Q3 = (a): a ContractError, with R7.
  >
  > R1 (clearance). Nothing that depends on α20 ships before the owner clears NBS Handbook 109. Record the C4 sha256, page and table, plus the register and clearances rows. If it is refused, PR2 stops, as you said. Send the clearance question to the coordinator (v89, session_01G7qCujjotcSwi7HjThzZ1v) as 2–4 options.
  > R2 (fault basis). Every SC path reads 20 °C R: max Ik, the min-case start, SCR/ESCR (strength_outages), island_sc, island_sc_seq, and anything else that calls calc_sc or reads net.line R for a fault. Sweep the callers: grep every reader of `r_ohm_per_km` and `net.line` in shortcircuit, strength, island_*, protection and duty. List each in the PR body as operating or r20, with a reason. Test 3 pins byte-equal max Ik, and min Ik byte-equal to master for a campus with and without r_basis (GK A (58) 1: check every handler, not only the obvious ones).
  > R3 (disclosure). Every loss and load-flow output that now uses the operating R states its basis in the result: "conductor R at 90 °C (assumed, XLPE continuous), AC 50/60 Hz; upper bound at light load". That covers the campus flow and losses cards, the reports and the voltage-drop check. Pin one card literal. Results without a library cable stay byte-equal.
  > R4 (harmonics). harmonic_scan reads r20 (no temperature uplift, and no fundamental skin effect under its own per-harmonic R scaling). That is the least damping, so it is conservative for resonance, and it keeps #2885's filter basis digest stable. If the scan already scales R with h from the line R, show that skin effect is not counted twice. Add a test that the scan's impedance is byte-equal with and without r_basis.
  > R5 (exports). Each exporter names its R basis in its note. DGS: PowerFactory's TypLne rline is the 20 °C resistance, and PowerFactory applies its own temperature correction. So DGS writes r20, or you show from a public source that rline is at operating temperature. RAW, seq and EMT: write the load-flow R with a note "R at 90 °C operating (assumed)". Pin a test per format.
  > R6 (library coverage). Run a test over every shipped cable in campus_assets.yaml: each r_basis is one operating_r accepts. Fail on any copper or other entry, and never let the build raise on a shipped cable. The basis is validated at library load and refused by name (entry and field), like other library fields.
  > R7 (aggregate). Before choosing (a), check whether any current producer (the invest selection, aggregate collectors, FEEDER_R/TIE_R) can emit a mixed set in an ordinary run. If one can, (a) breaks normal builds. Then aggregate both sums instead, an operating R and an r20 per member, carried as two fields: no basis needed and no silent drop. Say which in the PR body, with a test.
  > R8 (oracles). Test 1 is as planned: mpmath Bessel, kθ in Decimal by hand. Test 2's P_loss = 3·I²·R_op·L is a written literal from your hand numbers, never recomputed from operating_r in the test. Pin the before/after table (Al95 to Al400, 50 and 60 Hz) as literals at 4 dp.
  > R9 (saved specs). Test 4 captures master's build, flows and Ik as literals or digests before the change (GK A (32): never a monkeypatched None). The pack: a new version only; old versions are byte-for-byte; the SHIPPED_SHA256 guards that move are listed.
  > R10. Run mutants on cable_r, the ingest lines, fault_basis and every swap site. List each survivor with a killing test or an equivalence argument (GK A (59) 2).
  >
  > Amendments since: R5 as above (23:04Z); R1's coordinator is now v90, session_01G7qCuiV2Nioidb4aSaRxM6.
- 2026-12-19 01:05Z, owner: LG05-NBS109 = (a), NBS Handbook 109 Table 1 EC-H19 α20 cleared (R1); register and clearances rows added.
