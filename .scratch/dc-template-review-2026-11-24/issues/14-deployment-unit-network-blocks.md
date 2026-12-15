<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 14 Campus as repeated deployment units on MV radial feeders (design spec)

Status: done (S1–S4; S3 #2721, S4 #2731)
Model: claude-opus-5-5
Review: GK A + UX
Blocked by: none (owner answered C1–C6, DC14-DU-1)
Size: L (four slices)
Source: owner decision DC14-DU-1 (2026-12-08): model a large campus as repeated deployment units, design first.
Confidentiality: SAGC-1. Public standards and generic engineering only. No client, consultant or vendor names, no reference-design or scope text, and no client figures.
Severity: major

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

## Problem

`eh_datacenter` and `eh_datacenter_staged` model the campus as one lump (`project_templates/eh_templates.py:484-597`):

- Buses: `grid` (132 kV, PoC) → `grid_import` Link → `dc_mv` (33 kV) → `site_transformer` Link (80 MW) → `it_bus` (11 kV, `eh_critical`).
- Loads: `it_load` on `it_bus`; `cooling` and `offices` on `dc_mv`.
- Gensets and PV sit on `dc_mv`. `ups_battery`, `bess_new` and `bess_smoothing_new` sit on `it_bus`.

A large campus is not built that way. It is built from a repeated block, the **deployment unit (DU)**, plus one **core unit** for site-wide services. Each unit hangs on its own MV radial feeder from the site MV switchboard. Inside a DU, one transformer group per load class feeds its own bus:

| Class | Voltage (editable default) | Load | Rating per transformer (editable default, assumed) |
|---|---|---|---|
| compute | MV / 480 V | IT (critical) | 4 MVA |
| support | MV / 415 V | critical support (controls, lighting, small fans) | 2 MVA |
| chillers | MV / 4.16 kV | chiller compressors (MV motor load) | 4 MVA |
| mechanical | MV / 415 V | pumps, air handling, other mechanical | 1.5 MVA |

Nominal voltages follow IEC 60038 and ANSI C84.1. Transformer data follows IEC 60076. The short-circuit study is IEC 60909.

With one lumped 80 MW transformer onto one 11 kV bus, the electrical studies cannot see:

- the fault level at each LV board. A 4 MVA, ~6 % unit gives roughly 80 kA at 480 V, which sets the LV switchgear class;
- one schedule row per real transformer and feeder;
- the loss of one DU transformer as a partial outage instead of the loss of the whole IT bus;
- the MV motor load of the chillers at 4.16 kV, which feeds the motor-start screen.

## Load split

Inputs per hour `t`, taken from the network the LP solves. The expansion conserves what the LP sees, so it never recomputes the load:

- `IT(t)` = the `it_load` series. `dc_load_profile.hourly_parts` builds it as IT MW × u(t).
- `NONIT(t)` = the `cooling` series. Today this is `(1 − critical_share) × facility`, written by `_apply_dc_profile` (`eh_templates.py:1038-1063`). With `critical_share = 1/PUE` it equals `IT × (PUE − 1)`. The spec does not change that existing relation.
- `OFFICE(t)` = the `offices` series.

The split, with `N` DUs and the shares as editable, assumed defaults:

- IT per DU = `IT / N`, all on the DU's compute bus.
- Non-IT to the core unit = `core_share × NONIT` (default 0.10). The rest, `(1 − core_share) × NONIT / N`, goes to each DU.
- Within each unit, non-IT is split over classes: chillers `chiller_share` (default 0.65), mechanical `mech_share` (default 0.25), support the remainder (default 0.10; see choice C3).
- Offices go to the core unit's support bus.
- Conservation: Σ over units and classes equals `IT + NONIT + OFFICE` at every hour, exactly (test to 1e-9 MW).

**One campus load per (unit, class, source series).** `draft_campus` rates each load at its own maximum (`gridspine/producers/campus.py:577`, `p_set_t[lname].max()`), so the split never merges two source series into one load:

- Each DU gets three campus loads in its non-IT classes, each a share of `cooling`, and one IT load, a share of `it_load`.
- The core support bus keeps two separate loads: `offices`, and its share of `cooling`.

Each split load's peak is then exactly its share × its source's peak, and Σ split `p_mw` per source load equals that lumped load's `p_mw`.

A class's rated demand is the sum of the peaks of its loads. With today's sources that is one load per class, except core support. The sum is the conservative figure that the transformer check in D1 and D6 uses.

## Design decisions

Each decision gives the recommendation first, then the alternatives. The ones marked **owner** were the owner's choices, answered under [Owner decisions](#owner-decisions).

### D1 Data model: an optional `layout` block in the `dc_load` spec

**Recommended.** Add an optional `layout` to `DataCentreLoadSpec`, stored in the `dc_load` marker block (`dc_load_profile.meta_block`, key `dc_load`):

```yaml
layout:
  du_count: 8                 # N; suggested = ceil(IT MW / du_it_mw), editable
  du_it_mw: null              # optional; derives du_count when du_count is absent
  feeder: {length_km: 0.3}    # one MV radial cable per unit, assumed
  classes:                    # per DU; count × rating, LV kV, impedance %
    compute:    {count: 2, mva: 4.0, lv_kv: 0.48,  z_pct: 6.0}
    support:    {count: 1, mva: 2.0, lv_kv: 0.415, z_pct: 6.0}
    chillers:   {count: 1, mva: 4.0, lv_kv: 4.16,  z_pct: 6.0}
    mechanical: {count: 1, mva: 1.5, lv_kv: 0.415, z_pct: 5.0}
  core:
    classes: {support: {count: 1, mva: 2.0, lv_kv: 0.415, z_pct: 6.0},
              mechanical: {count: 1, mva: 1.5, lv_kv: 0.415, z_pct: 5.0}}
  shares: {core_share: 0.10, chiller_share: 0.65, mech_share: 0.25}
```

- Every default is listed as assumed in the ledger (`dc_load_profile.ledger`), as for the existing spec fields.
- With no `layout`, nothing changes: the network, the marker bytes, the campus YAML and every hash stay identical to master (ruling #2013 L1).
- The MV bus of each unit takes the site MV voltage (`dc_mv` `v_nom`). Unit and class buses are named `du01_mv`, `du01_cmp`, `du01_sup`, `du01_chl`, `du01_mec`, `core_mv` and so on, and fit the campus 12-character short id.
- Validation at create and update refuses, naming the class and the unit:
  - a per-DU class peak above `count × mva × 0.95` (the campus sizing PF, `campus.py` `SIZING_PF`). See choice C6;
  - shares outside [0, 1], or `chiller_share + mech_share > 1`;
  - `du_count < 1`.

**Alternatives.**
- (b) A separate template id `eh_datacenter_du`. This duplicates the template's tables (island sidecar, TEMPLATE_META, PoC table, display names) and splits every reader.
- (c) A network-level layout read from tags on buses. The Guided form has no way to edit tags, and the layout would live in two places.

**Surfaces.**
- Guided: the DC card (`pypsa-gui/frontend/src/pages/hubDesign/cards/DcLoadForm.tsx`) gets an on/off for "Model the campus as deployment units". When on, it shows the DU count (pre-filled with the suggestion) and a read-only class table.
- Expert: the same section in `NewProjectWizard.tsx` and an Expert edit of an existing project. It edits the class table (count, MVA, LV kV, %Z), the core unit, the shares and the feeder length.
- Both post the same `dc_load.layout` body to `POST /from_template/{id}` and through `services/dc_load_update.py`.
- Chat reads the layout through the existing DC load read. A write goes through the same update service; no new tool unless the harness inventory asks for one.

### D2 Where DUs exist: lumped LP, expanded electrical net (owner, C1)

**Recommended.** The PyPSA network and every LP stay lumped (`dc_mv`, `site_transformer`, `it_bus`, the three loads). The campus pandapower net expands the DUs:

- `gridspine/producers/campus.py` `draft_campus(n, island=None, f_hz=None)` gets `layout=None`. When a layout is given, the draft replaces the Link into the `eh_critical` bus, and that bus, with the DU tree:
  - site MV switchboard (`dc_mv`) → one MV cable per unit → unit MV bus → one transformer per class instance → class bus → class load.
  - The Link and the buses are found from topology (the `eh_critical` bus and the Link whose `bus1` it is), never from names (GK A ruling 2026-11-26).
  - Only electrical-to-electrical Links (both buses electrical) count as feeders. A layout is refused when the topology is ambiguous: no `eh_critical` bus or more than one, or no feeder or more than one into it.
  - **The three loads.** IT is the single Load on the `eh_critical` bus; zero or more than one is refused. Non-IT and office are the Loads named `cooling` and `offices` on the feeder's `bus0` (the site MV bus); a missing or duplicated one is refused. These are the names the template and `dc_load_update` already write, which is why they are named here and found by topology everywhere else.
  - **Fail closed.** The draft places only the IT load, the feeder Link and the storage of D3 (`ups_battery`, `bess_new`, `bess_smoothing_new`, all found as StorageUnits on the `eh_critical` bus). Any other component on that bus is refused, and the refusal names each one: a Load, Generator or StorageUnit, or a Link with only one electrical end there. Nothing vanishes silently.
- `cooling` and `offices` on the MV bus are replaced by their split loads.
- The rest of the draft does not change: generators, PV, the PoC and `grid_import`.
- `gridspine/ingest/campus.py`, `campus_bundle.py`, `raw_writer.py`, `dgs_writer.py` and `emt_pack.py` already iterate buses, transformers and lines generically and only fix `GRID`, so they need no change beyond count tests.

Why: the LP's question (how much energy and capacity, when) does not depend on the DU topology. Expanding it would multiply buses by ~5N and break the dozen readers that hard-code `it_bus`, `dc_mv`, `it_load` and `cooling`:

- `services/dc_it_energy.py:40-42`
- `services/solver/dc_curtailment.py:46-48`
- `services/profile_gen/families.py:176`
- `services/growth_placeholders.py:39-40`
- `services/template_display_names.py:59-69`
- `services/dc_architecture.py:588,610,828`
- the island sidecar (`eh_templates.py:2366`), with `services/adequacy/smoothing.py:192` and `services/solver/island.py:1207,1537,1911`

**Alternatives.**
- (b) Expand the PyPSA network too: per-DU buses, loads and transformer Links, so the LP and the MC see the outage of one DU transformer. All the readers above are rewritten to work by role, and LP solve times grow.
- (c) Expand the network, and cluster it back to the lump for the solve. This adds a cluster/de-cluster seam, and the readers still need roles.

### D3 UPS and BESS in the expanded net (owner, C4)

**Recommended.** `ups_battery` and any built `bess_new` / `bess_smoothing_new` on the `eh_critical` bus are split pro rata over the DU compute buses, each instance at `1/N` of the rating. With more than one compute transformer per unit, each compute bus instance carries `1/(N × compute count)` (GK A (48), S2 Q1), since D3's `1/N` assumed one compute bus per unit. This keeps today's "behind the site transformer" meaning. It is a static model only: the UPS converter element stays out of scope.

**Alternative.** (b) One aggregate block on the core unit's support bus. This is simpler, but it places the fault infeed and the converter in the wrong place for the LV fault study.

### D4 Staged template (owner, C5)

**Recommended.**
- The electrical studies use the build-out layout: the last period's DU count, `ceil(phase IT / IT per DU)`, with the DU size fixed by the build-out. Each drawn DU carries build-out IT / N, so a phase's count is `ceil(N × phase IT / build-out IT)` and the last phase gives exactly N (GK A (54) Q3).
- The report lists the DUs in service per phase.
- `eh_energization_mw` is unchanged.

**Alternative.** (b) One campus net per period. The studies would run per period, which multiplies the SC and schedule runs and is not needed until per-phase switchgear staging is asked for.

### D5 Support-class load (owner, C3)

**Recommended.** Support carries the remainder of the DU's non-IT, `1 − chiller_share − mech_share` (default 0.10). No transformer then sits unloaded in the loading and SC studies.

**Alternative.** (b) Support is rated only, with no load. This suits a campus where support is fed from the compute boards, but it leaves a transformer with no load row.

### D6 Over-rating at create (owner, C6)

**Recommended.** A class peak above its transformer group's rating is refused at create and update, naming the unit and the class (like `_check_dc_peak`).

**Alternative.** (b) The layout is accepted, and the equipment schedule and the report flag the row as overloaded.

### D7 Default on or off (owner, C2)

**Recommended.** Off for every template create unless the form turns it on. Saved projects and the template's published results stay byte-identical. The Guided card suggests turning it on above a threshold, for example IT ≥ 20 MW (assumed).

**Alternative.** (b) On by default for new creates of the two DC templates. Each changing PR then states the before/after template results (MONEY-YR-SEED-1 pattern).

## What each study reads from the new shape

| Study | Reads today | With a layout |
|---|---|---|
| Short circuit, `gridspine/static/campus_sc.py` | IEC 60909 at every campus bus; ratings from `ik_rated_ka` by bus name | Runs at every DU bus unchanged. Class buses get default `ik_rated_ka` per LV class (assumed, editable), so the 480 V boards are judged rather than unrated. A bus without a rating reads "not evaluated", never PASS. |
| Equipment schedule, `services/equipment_schedule.py` | Campus run directory (`transformers` in the YAML, sizing CSVs) | One row per transformer and feeder. Identical DUs are grouped as `N × (class, MVA, kV)`, with a per-unit expansion on demand. Issue 09's switchgear and cable rows pick the feeders up generically. |
| Grid readiness, `services/adequacy/grid_readiness.py` | `eh_poc`, `eh_sk_mva`, the `dc_load` envelope and spec, ledger, island_config | PoC side unchanged. The ledger adds the layout's assumed defaults. `_load_words_key` stays, and a layout key is emitted only when present, so the hash of a report without a layout is unchanged. |
| Sizing loop, `services/adequacy/sizing_loop_runner.py` | Sizes one link (`inp.link`, the PoC) against a library; writes `pq_s_n_mva` | Unchanged: it sizes the PoC in the lumped LP. DU transformers are typed in the layout, not optimised (out of scope). |
| Transformer N-1 (FMEA / MC) | `site_transformer` outage data (`eh_templates.py:597`) | Unchanged in the LP (D2). The report notes that a single DU transformer outage loses at most `1/N` of IT, as a sentence, not an MC result. |
| Smoothing / BESS, `services/solver/bess_roles.py`, `load_smoothing.py` | `eh_bess_role` | Unchanged (LP lumped). The expanded net places them per D3. |
| Report, `services/reports/chapters.py:468`, `services/results/grid_risk_production.py:564` | `site_transformer` as the place word | The grid-readiness chapter gets a "Campus layout" table (units, classes, ratings, peak load per class, loading %), only when a layout exists; there is no electrical chapter. The `site_transformer` place word stays, because grid risk's MC runs on the lumped link; the 1/N sentence is added only with a layout (GK A (54) Q2). |
| Chat | `campus_draft_campus` (`services/chat_dispatchers/campus_electrical.py:52`) | Passes the marker's layout to `draft_campus`. The DC load read shows the layout. |
| EMT / RAW / DGS export | Generic over the campus net | Larger net. Issue 50's bus and branch count test counts the expanded net. |

## Migration and fingerprints

- **Saved projects.** No layout means no change, so no migration is needed. The marker carries no schema version today (`template_marker.py` says cases read their base's marker). `layout` is optional, and a reader of an old marker sees none.
- **LP fingerprints.** `workflow_tools._network_input_fingerprint` and `adequacy/portfolio.network_fingerprint` hash the network. The network is unchanged by a layout (D2), so LP runs do not go stale when only the layout changes. This is correct: the LP does not read it.
- **Campus study.** `_stale` (`services/campus_electrical_service.py:975`) pins only the study's saved `campus.yaml` and `network.nc`, and a layout-only edit changes `eh_template.json`, which neither pin reads. S3 therefore adds a **layout pin**:
  - `draft()` records the digest of the marker's layout (`draft_layout`, canonical JSON) beside `campus.yaml`; the run copies that record into a run sidecar, never into gridspine's manifest. The run reads the saved `campus.yaml`, so a layout edit with no redraft stays stale (GK A (54) Q1, condition 1).
  - Known edge: a layout campus drafted before S3 has no record and reads stale until it is drafted again.
  - Known edge, intended: a hand edit of `campus.yaml` after a draft keeps that draft's layout record. The record says which layout the file was drafted from; the edit itself is caught by the campus pin, and the next run reads the edited file.
  - Fresh when neither the manifest nor the marker has a layout.
  - Stale when the marker has a layout and the manifest has no digest, when the manifest has a digest and the marker has no layout (a removed layout), or when the digest moved.
  - A no-layout run writes no layout sidecar, pinned against a literal (standing ruling 6).
  - A new study run rewrites `campus.yaml`, so `campus_sha256` and `campus_study_hash` (`:1244`) follow as usual.
- **Report evidence.** `reports/evidence.evidence_hash` changes only for projects with a layout. A test pins the byte-identity of a no-layout report against a literal hash taken from master (ruling #1773 W1).
- **EMT pack.** Per-file sha256 and `data_hash` change with the net, as for any campus change.

## Related issues

- **05b hall / PDU / rack.** It is reported only, with no new buses. It nests under DUs: each DU's compute bus feeds k halls. When both are on, a check notes when halls × PDUs × racks × kW differ from `N × IT per DU` by more than 10 %, the same tolerance 05b uses. 05b stays independent and lands in either order.
- **13 cooling plant.** When 13's cooling block is on, `NONIT` comes from IT heat ÷ COP(T), not the PUE share. The chiller class load is then 13's chiller electric load, and mechanical and support split the rest. 13's chiller capacity also gives the chiller-class rating suggestion and the motor-start data at 4.16 kV. Either can land first; the class split reads whatever the `cooling` series holds.
- **Study chain 50 (PSCAD network).** It exports the campus net, so with a layout it exports the expanded one. An aggregated-equivalent export (one DU modelled in detail, the others lumped) is a follow-up for 50 if EMT run times demand it. It is not part of this issue.
- **09 equipment schedule.** Feeders and class transformers become schedule rows through the generic campus path.

## Slice plan

Each slice is one PR of up to about 1,500 lines (PR-SIZE-1), with a gatekeeper plan before code.

1. **S1 Layout spec, split and marker (GK A).**
   - Files: new `services/dc_layout.py` (spec, defaults, `split(layout, it, nonit, office) -> dict`, validation); `services/dc_load_profile.py` (spec field, ledger rows); `project_templates/eh_templates.py` (`dc_load_spec`, `dc_load_meta` pass the layout through).
   - Tests:
     - conservation at every hour to 1e-9;
     - refusals named by class and unit;
     - the over-rating refusal at its exact boundary: a class peak equal to `count × mva × 0.95` is accepted, one step above is refused (literal tolerance, ruling 2);
     - `chiller_share + mech_share = 1` is accepted, one step above is refused;
     - whole-dict mapping test against a hand-written split, including a zero share;
     - no-layout marker byte-identical to a literal.
2. **S2 Expanded campus net (GK A).**
   - Files: `gridspine/producers/campus.py` (`draft_campus(..., layout=None)`, topology-derived replacement); `gridspine/static/campus_sc.py` default LV ratings; callers in `services/campus_electrical_service.py` and `services/chat_dispatchers/campus_electrical.py` pass the marker's layout.
   - Tests:
     - bus and transformer counts equal `1 + N × (1 + Σ class counts)` plus the core, plus the untouched rest;
     - per source load, Σ split `p_mw` equals the lumped load's `p_mw`. This includes a case where `offices` and `cooling` peak in different hours, so a merged core load fails it;
     - one refusal test each: ambiguous topology (two `eh_critical` buses, two feeders), a missing or duplicated IT, `cooling` or `offices` load, and an unplaced component on the `eh_critical` bus (Load, Generator, StorageUnit, single-ended Link), each named in the message;
     - a Link with a non-electrical end is not counted as a feeder;
     - SC runs at a 480 V bus with a rating;
     - RAW, DGS and EMT writer→reader count tests on the expanded net;
     - a no-layout `campus.yaml` is byte-identical.
3. **S3 Readers (GK A).**
   - Files: `services/equipment_schedule.py` (DU grouping); `services/reports/chapters.py`, `services/results/grid_risk_production.py` (layout table, place word); `services/adequacy/grid_readiness.py` (ledger, key only when present); `services/dc_load_update.py` (accept and validate `layout`, network untouched); staged per-phase DU count.
   - Tests:
     - schedule grouping, both whole-dict;
     - a layout-only edit makes the campus study stale through the layout pin, while `network.nc`'s bytes and the LP fingerprint stay unchanged, each asserted independently;
     - the layout pin is fresh with no layout on either side, and stale when a layout exists and the manifest has no digest;
     - removing a layout makes the study stale: the manifest has a digest and the marker has none;
     - a no-layout manifest has no layout key (literal);
     - a no-layout report hash is pinned against a literal.
4. **S4 Surfaces (UX, then GK A for the API).**
   - Built (DC 14 builder (3)): `dcLayout.ts` + `dcLayoutParity.json` (constants and suggested-N cases, held equal to the backend by `test_dc_layout_form_parity.py`), the create form's "Campus layout (optional)" section, `DcLayoutFields.tsx` (Expert editor in the IT load's Data-centre set-up; Guided summary in section 4 with "Edit in Expert ›"). No route, engine or chat change. A layout save adds no undo step, so Remove asks once.
   - Files: `pypsa-gui/frontend/src/pages/hubDesign/cards/DcLoadForm.tsx`, `dcLoadForm.ts`, the Expert wizard section; chat read output.
   - Tests: form defaults equal the backend defaults (as `test_dc_load_form_defaults.py`); Guided and Expert post the same body; vitest for the on/off and the class table.

Each PR states its before/after template results: none while D7 stays "off".

## Out of scope

The owner did not ask for these now:

- a UPS converter element (rectifier and inverter with its own fault and harmonic model);
- dual supply / split bus (A/B feeds, 2N, tie breakers) at DU or site level;
- BESS at MV;
- DU-level LP or MC outages (D2 alternative b);
- optimising DU transformer ratings;
- unequal DUs (per-DU IT or per-DU class tables);
- per-DU harmonic studies (08);
- an aggregated-equivalent EMT export (see 50).

## Owner decisions

The owner answered every open choice on 2026-12-08 (DC14-DU-1, `docs/agents/owner-decisions.md`), each with the recommended option:

- **C1 (D2):** DUs live in the campus electrical net only; the LP stays lumped.
- **C2 (D7):** off unless the form turns it on; Guided suggests it above ~20 MW IT.
- **C3 (D5):** the support transformer carries the remaining non-IT (default 10 %).
- **C4 (D3):** UPS and BESS are split pro rata over the DU compute buses.
- **C5 (D4):** one campus study on the build-out layout, with DUs in service listed per phase.
- **C6 (D6):** a class load above its transformer rating is refused at create and update, naming the unit and the class.

The alternatives under D2–D7 are kept as the record of what was weighed, not as open options.

## Comments

### 2026-12-09 GK A (47) plan GO for S1, with conditions (verbatim)

Open choice: (a). Core support takes 1 − mech_share of the core's non-IT, and DU support takes 1 − chiller − mech, so conservation holds by construction. The ledger must say where the core's chiller share went (a row like "core has no chillers class: its chiller share is carried on core support (assumed)"). A whole-dict test pins core support = (1 − mech_share) × core_share × NONIT. Tell the coordinator it's an owner-visible assumption so it can go beside C3. Don't block on it.

S1-1 The default layout must pass on both DC templates. Test the D1 default layout on eh_datacenter and eh_datacenter_staged at their default IT and PUE, and assert it's accepted. If the default core support or mechanical rating refuses at the template's own defaults, the defaults are wrong, and you tell me before code. Turning D7 on must never refuse every user.

S1-2 The derived DU count is consistent with check. resolve_du_count's ceil uses the same 1e-9 tolerance as check: at an exact multiple (it_mw = k × count × mva × 0.95) it gives k, never k+1 from float error, and the resulting N never fails check on IT. Test the exact-multiple boundary for both the du_it_mw path and the compute-rating path, and assert check(resolve(...)) accepts IT at that boundary.

S1-3 Missing series. If a template network lacks the it_load, cooling or offices series, the refusal names the series as a DcLoadError. It never raises KeyError and never yields a zero split. One test per missing series (monkeypatched network).

S1-4 Conservation test independence (standing ruling 1). The expected total comes from the input series (IT + NONIT + OFFICE as given), never from re-summing split's output in the same way the code does. The different-peak-hour case asserts Σ per-source peaks, so a merged core load would fail it.

S1-5 The no-layout pins are literals taken on master (marker sha256 for both templates, ledger rows), as planned. Also pin that a create with layout: null in the body dumps the same bytes as no layout.

### 2026-12-09 GK A (47) S1-1 ruling: derived class counts (spec change to D1, owner-visible beside C6)

At the templates' own defaults the fixed core support count (1 × 2.0 MVA) refused (core support 2.46 MW > 1.9 MW), and DU chillers refuse at PUE 2.0. GK A picked option (1), widened (verbatim):

- count_derived = the smallest count with count × mva × SIZING_PF ≥ that class's rated demand (Σ of its loads' peaks), with the same 1e-9 tolerance as check, and at least 1. The ledger row says "derived". An entered count is checked and refused as planned (C6), never silently raised.
- The derived counts are bounded (≤ 99, like du_count). Beyond that, refuse and name the class.
- "Entered" means present in the request body. The defaults in the D1 table are mva, lv_kv and z_pct only, with count unset. Record this in the issue as a spec change to D1, owner-visible beside C6, and tell the coordinator.
- Tests: S1-1 at default IT with PUE 1.3 and 2.0 (both templates) accepted; the derived count at the exact boundary (demand = k × mva × 0.95 gives k); the resolve-then-check consistency (S1-2) for class counts; an entered count below demand refused naming the unit and class.

D1's `count` values in the YAML example are therefore not defaults: an unset count is derived per class. Where neither `du_count` nor `du_it_mw` is entered, the DU size is the D1 example compute group (2 × 4.0 MVA × 0.95 = 7.6 MW IT per DU, assumed), so N = ceil(IT MW / 7.6).

### 2026-12-09 GK A (48) plan GO for S2, with conditions (verbatim)

Q1 (a). Split one unit per compute instance at 1/(N×count). It matches C4's "pro rata over the DU compute buses" (D3's "1/N" assumed one compute bus per DU); write that as a sentence in D3. Q2 (a), with a follow-up issue filed under .scratch with Status: ready-for-agent. Q3 (a).

S2-1 Seam validation. gridspine refuses a malformed layout dict as a ContractError that names the unit, class and field, before it drafts anything: N or count < 1, not an int, or > 99; mva, lv_kv, z_pct or feeder_km not finite or out of range (feeder_km ≥ 0, the others > 0); an unknown class or source key; per-source fractions not summing to 1 within 1e-9. Test NaN, inf, 0 and a non-int count once each (standing ruling 4 spirit).

S2-2 pypsa_share conservation in ingest. Besides 0 < s ≤ 1 (NaN and inf refused), units that share a pypsa_name must carry pypsa_share on every one of them, and the shares must sum to 1 within 1e-9. Otherwise ingest refuses and names the pypsa_name. A share set that loses or doubles load never passes silently. Test both a short sum and a missing share.

S2-3 Conservation from inputs (standing ruling 1, S1-4). Assert both the static p_mw (Σ split p_mw per source = the lumped Load's p_mw read from the network) and the hourly check as you planned. The expected values come from the network and series, never from re-summing the draft's output. Keep the different-peak-hour case, with cooling and offices as separate loads on core_sup1.

S2-4 Storage set. Placed storage is exactly ups_battery, bess_new, bess_smoothing_new, and staged bess_new_<yyyy> matched by an anchored regex. Any other StorageUnit on the critical bus is refused by name, so drop "every StorageUnit" from the plan text. Split units copy every field the lumped draft writes today, and read the rating from the same field (p_nom vs p_nom_opt), so a zero or unbuilt unit behaves as it does today. Test: Σ p and Σ e over the split units equal the lumped unit's literals, and a stray StorageUnit (say "ups_extra") is refused.

S2-5 Count literals against the no-layout draft. Bus, transformer and line counts are whole-number literals for N=3 with mixed counts, and you also assert them as deltas from the no-layout draft of the same network. Count −1 for the removed critical bus and −1 for the feeder, if it drafts as a transformer today, so a kept-but-orphaned critical bus fails. Assert that no element still references the removed bus.

S2-6 Name limits at the boundary. Test the longest names (du99 and count 99, so du99_cmp99, and the load names) through the RAW, DGS and EMT writer→reader round trip, and assert every name is unique. If any writer truncates, the draft refuses that layout rather than writing colliding names.

S2-7 SC ratings. The LV kV table lookup uses the same tolerance as the code's other float keys. An off-table kV reads "not evaluated", never PASS or FAIL (tested). The default rating's "assumed" source is recorded at write (GK A (44) #2176 ruling) and shows in the SC result. The MV cable r/x/c and max_i_ka, and the transformer vkr/pfe/i0, carry "assumed" the same way the existing size-class values do.

S2-8 Island fan-out readers. Test that each of the two service readers (campus_electrical_service island unit_ids, campus_island_cuts.refresh_ratings) refuses with the named "not yet supported with a deployment-unit layout" message on a shared pypsa_name, and never takes last-wins. List in the PR body every reader of pypsa_name you found, with its disposition: fanned out, share-aware, refuses, or not affected.

S2-9 No-layout identity. Keep the sha256 literal taken on master. Also pin that a marker with layout: null gives the same bytes. Put the chat path under one test (campus_draft_campus with a layout marker gives the expanded counts), since the spec names that file; that needs no dispatcher edit.

Before the OK: mp-code-review against the issue, and scripts/coord/mutants.py on producers/campus.py, campus_sc.py, ingest/campus.py and dc_layout.draft_layout. Put survivors, or why each is equivalent, in the body. Keep it ≤ 1,500 lines (PR-SIZE-1). If it goes over, name the split first (e.g. the island fan-out moves to its own PR).

- Status sweep 2026-12-12: Partial: S1 (#2461), S2 (#2474) and 14b island readers (#2547) landed. Left: S3 readers (schedule grouping, layout pin, report table) and S4 Guided/Expert surfaces.

### 2026-12-14 GK A (54) plan GO for S3, with conditions (verbatim)

Answers: Q1 (a), Q2 (a), Q3 (a), as you recommend. For each, update the spec text in the issue, because each changes its wording (:190 "captured when the study runs", :181 the place-word swap).
- Q1: the run reads the saved campus.yaml (campus_electrical_service.py ~2391), so the digest from the marker at run time would read fresh after an edit with no redraft. Record the draft_layout digest in draft() only, never in the planned_draft preview.
- Q2: keep `site_transformer`, because grid_risk's MC runs on the lumped link. Add the 1/N sentence and its wording key only when a layout exists (#2013 L1).
- Q3: drawn DUs are build_out/N each. With du_it_mw = 30 and build-out 100, N = 4 at 25 MW, so a 30 MW phase needs 2 drawn DUs, not 1.

Conditions:
1. Pin storage: don't write into gridspine's `work/manifest`. Gridspine writes it, and it is hashed as an input elsewhere and feeds the MILP basis (~2602, ~2751). Copy the draft record into a run sidecar under work/ (like PROFILE_USED_FILE / CONTINGENCY_USED_FILE), which `_publish_run`'s rename makes atomic. No-layout runs write no file. Read the record and campus.yaml together at run start. `_stale` uses Pin("dc_layout", recorded or "none", now or "none"). Tests:
   - no layout on either side → fresh;
   - layout with no record (an S2 draft) → stale; name it as a known edge in the issue;
   - layout removed → stale;
   - marker edited with no redraft → stale;
   - a `phases` edit that moves derived counts → stale.
2. Canonical JSON: `json.dumps(sort_keys=True, allow_nan=False)`.
3. Fold regex: your `du\d\d_<cls>` matches nothing. Transformers are `DU01_CMP1_T` (tags CMP/SUP/CHL/MEC plus an instance number), feeders `DU01_FDR` (gridspine/producers/campus.py ~326, ~512-525). Build the pattern from LAYOUT_CLASS_TAG (anchored), not a new map, and gate the fold on the run's layout record, so a hand-named campus with no layout is untouched by construction.
4. Folded rows: state how `governing` (worst member) and `flag` (any member) fold. `members` stays outside COLUMNS. Say whether the xlsx is folded or expanded. Pin no-layout schedule JSON and xlsx bytes to a literal from master. Whole-dict tests for the folded and the expanded output, plus a case where one member differs (stays separate).
5. The schedule reaches the frontend EquipmentScheduleTab and the chat dispatcher. If folded rows change what the tab shows, tell UX before building (steward "before you build UI").
6. Report home: there is no electrical chapter on master (reports/assemble.py ~94). Name the home before code: a table in the grid_readiness chapter (chapters.py ~268-297), or a new section with its wiring. Emit it only with a layout, add no new Evidence field, and pin the no-layout evidence_hash to a literal from master.
7. `_layout_key`: say what it holds and who reads it. grid_readiness_payload copies only named keys (chapters.py ~286).
8. `layout` removal: pop the resolved `layout` key on removal, with a test that `null` drops both. A layout-only patch makes no undo step and no revision bump, and leaves network.nc bytes and `_network_input_fingerprint` unchanged, each asserted on its own.
9. Constants: import SIZING_PF (0.95) and TOL, never retype them. Boundary tests pin the literal (GK A (33)). in_service gives exactly N at build-out, with an exact-multiple boundary case.
10. Split: if the PR goes over 1,500 lines, name the S3a/S3b split before opening. Mutants on every changed guard, revert mutants, survivors in the body, and a release note.

### 2026-12-14 GK A (54) on the S3 answers to C4, C6 and C7 (verbatim)

C4, C6 and C7 are accepted as named, with one change to C4.
- The fold's `flag` must not be the first member's flag. Reasons on a row are joined, never one hiding another (GK A (36), GK A2 (10)). Either fold only members whose flags are equal, so differing flags stay separate rows (my preference: it matches "rows that differ stay separate"), or join the distinct flags in name order. Test: two otherwise-equal members with different flags, so neither flag is lost.
- Also pin `governing` with a case where members' `required_unit_mva` differ and the largest is not the first by name.
Everything else in your answers stands: the report table goes in the grid_readiness chapter with a payload copy only when present, the `_layout_key` contents and its two readers are as named, and the folded xlsx, capex None, members outside COLUMNS, the anchored LAYOUT_CLASS_TAG pattern gated on the sidecar, and expand=True at service level are all fine. Record this under `## Comments` too.

Builder: the fold joins the distinct flags in name order (the second option), and `source` is part of the fold key.

### 2026-12-14 UX (49) plan GO for S3 with word changes (verbatim)

1. Equipment schedule row.
   - Asset: "(8 × 2)" is ambiguous. Use "·" for data in a cell (rule ak): "DU01–DU08 compute transformers · 2 per unit". Qty already carries the 16.
   - Location: use "·", not "/", and capitalise: "Each unit: DU01_MV · DU01_CMP1". Bus ids as the network names them are fine.
   - The xlsx gets the same words.
2. Report Grid readiness chapter.
   - Spell "DU" out once per chapter, at the first table: "Campus layout (deployment units, DU)". The second table title is "Deployment units in service per phase".
   - The sentence must carry the real share, computed per project, never a literal "1/N": "One DU transformer out of service loses at most 1/8 of the IT load." Better still, "at most 12.5 % of the IT load". Pick one form and pin it with a test for N=8 and an odd N.
   - Table cells: "2 × 3.2 MVA" with a non-breaking space before the unit. Loading is a figure right-aligned in mono (rule ap), and unit/class are text, left-aligned.
3. Unchanged no-layout output pinned by byte literals: good.
Send me the S4 form layout before you build it, as you planned. No shots are needed for S3 while no UI can create a layout. The PR body says so, and the report tables get one docx/xlsx text check in a test.

Builder: the sentence uses the "1/N" form with the project's own N.

### 2026-12-14 UX (49) plan GO for S4 layout (verbatim)

> Choices:
> - Q1 (a): a read-only Guided summary "8 DU · 2 × 4 MVA compute per unit" plus "Edit in Expert >". That link is cross-mode, so it goes through withReturn and the Back pill names the Guided card's own title.
> - Q2 (a): "sized at create" now, the real counts after.
> - Q3 (a): no toggle in S4. I'll file "Show each unit" as a follow-up.
>
> Wording and layout:
> 1. Collapsible title: "Campus layout (deployment units, DU) (optional)" chains brackets (rule aj). Use "Campus layout (optional)", and let the first field carry the term: "Deployment units (DU)".
> 2. N field: the placeholder is just the number ("8"). Put the reason under the field as hint text that stays while typing: "Suggested: 8, from 2 × 4 MVA of compute transformers per unit." When N is left empty, the ledger line says it was derived.
> 3. Read-only class table at create: in Guided show Class · Transformers · MVA only. Expert adds LV kV and "Impedance (%Z)". Never use a bare "%Z" header.
> 4. IT ≥ 20 MW hint: make it point to the control: "Large campus: you can model it as deployment units under Campus layout below." Plain text, not a link.
> 5. Expert sub-section: label "Feeder length (km)", and label the shares in words (Core share · Chillers share · Mechanical share, in %). "Remove layout" discards entered classes, so either it is undoable through the existing undo step, or it asks once: "Remove the campus layout? The schedule goes back to one row per transformer." Then confirm with Remove / Cancel.
> 6. After a save the campus study shows the existing stale line. Make sure it is the standard "Out of date: the inputs changed after the last run. Run again to see the figures." (rule ag).
>
> Shots, Guided and Expert: the create form with the layout off, on with N empty (hint and "sized at create"), and on with N typed; the ≥20 MW hint; the Guided after-create summary and its Back pill; the Expert sub-section, and the remove confirm or undo.

### 2026-12-14 GK A (54) plan GO for S4, API side, with conditions (verbatim)

> Post derived counts absent, never resolved, so the S1-1 derivation stays live.
> a. Round trip: the PUT body is built from spec fields only. Add a GET→PUT round-trip test through the real routes: read a project whose marker holds a resolved layout (derived counts, demand_mw, the `layout` resolved block), send the editor's payload, and assert the stored spec is unchanged and no derived count is pinned (GLE-05 G5-1). If dc_load_spec accepts unknown or derived keys today, the test must show they are refused or stripped, never stored as entered values.
> b. Suggested N: the hint's inputs (per-DU MVA, units per DU, SIZING_PF, TOL, the 99 cap) come from the backend's own constants. Either the shared case file is generated from them, or a pytest asserts the TS constants equal CLASS_DEFAULTS/SIZING_PF/TOL. Don't write "2 × 4 MVA × 0.95" literally in TS without a parity test. The case file includes exact multiples, the ±1e-9 boundary and the cap, and both pytest and vitest read the same file.
> c. Defaults parity: compare to a hand-written expected dict as well as to the form constants, so a shared wrong value can't pass both (GK A2 (4)/(5)).
> d. Remove: `{layout: null}` from the editor is tested end to end (the marker loses both spec.layout and the resolved block). Create with `{}` and `{du_count: N}` is tested through POST /from_template.
> e. No chat change in S4 is fine. If any engine or route file changes after all, I re-review.
