<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# G1: the rest of the site facts, plan

Written 22 December 2026 on #3121's head f7ad25f419999dbcbce8a569199120e3961bdaa9 (master 0f35efbb). No code yet. Everything below about the templates was read from networks built from them, not solved.

`services/site_facts.py` holds the loads and their kinds (G2). G1 adds the other facts of `generic.md`. No engine reads them yet, so no result changes. G3 and G4 are the first readers.

## Where each fact comes from

The order is: the network, then the template's `site` block, else None. A fact is never guessed from a name.

| Fact | Read from | Reader that exists already |
|---|---|---|
| critical load | a Load on a bus tagged `eh_critical` | `eh_study.critical_buses` |
| grid: `connected`, `connected_export`, `absent` | links at the `eh_poc` bus. None there, or all of them open ties: `absent`. One that can carry power out of the site: `connected_export` | `archetypes.select_import_links`, `eh_readiness._is_open_tie` |
| one physical connection | the link field `physical_connection`, same text means one | none yet; the field is on `claude/one-connection-checks` |
| generating plant | no electrical load of its own | `campus.is_generating_plant` on `claude/generating-plant-reactive`; same rule, a test compares the two |
| products | a Load on a bus that is not electrical is a delivery; name, unit and bridging stores from the `site` block | - |
| goals | the `site` block, each with its source, all assumed | - |
| must run as an island: `always`, `on_request`, `never` | `always` when the grid is `absent`; else the `site` block | - |

## What the nine templates give

| Template | Grid | Critical loads | Product | Goal |
|---|---|---|---|---|
| eh_datacenter, _staged | connected | it_load | - | 3 h/yr |
| eh_microgrid, _staged | absent (the tie is at 0) | hospital_load | - | 3 h/yr |
| eh_h2_hub, _staged | connected | process_load | hydrogen | 3 h/yr, 99 % |
| eh_ammonia_staged | connected | process_load | ammonia | 3 h/yr, 99 % |
| eh_concentrator_staged | connected | site_services | concentrate | 3 h/yr, 99 % |
| eh_ipp_hybrid | connected_export | none | - | 97 % of the delivery without failures |

- **Critical is a fact of a Load only.** The electrolyser, the synthesis loop, the crusher and the mills are Links on a critical bus. By the bus rule alone they would all become critical. Today's readers count Loads only, and G1 keeps that.
- **Bought-in and lost product:** `__buy_nh3`, `__lost_nh3` and `__lost_concentrate` are Generators on the product's bus. `bought_in_counts` stays false.

## Two PRs

1. **1a, from the network, needs no other PR than #3121:** critical loads, grid, physical connection, generating plant, and the guard test.
2. **1b, needs #3098 on master:** products, goals and islanding, as the `Site`, `Product`, `Target` and `Source` of `integrated_design/contracts.py`.

**Guard test.** It counts, per engine file, the lines that name a template id, data centre, IT load or UPS. The counts are stored as today's exceptions. A higher count fails; a lower one asks to store the new number. Left out: `site_facts.py`, the template folders, and the files marked **D** in `generic.md`. Descriptions per template, such as `run_profiles.py`, stay in the count.

**Tests:** the table above for all nine templates; the generic site and an imported network; a project made before the `site` block; a tie that opens or closes by a time series; an export link with no import link; two connections of which one is open; a tag that is text; a product bus without a stated product.

## Open questions

1. **Contract per period (planning lead).** `Product.contract` is one number, but three templates have a contract that grows with the periods, for example hydrogen 10, 18 and 25 MW. A goal must hold in every period. Proposed: `SiteFacts` gives one `Product` per period, and `Product` itself does not change.
2. **Off-grid tie (GK A).** A tie that is normally open reads `absent`. If the user closes it, the site becomes `connected` by itself. Is that right, or should a site keep `absent` until the user says so?
3. **Owner decisions.** PRODUCT-GOAL-1, HYBRID-GOAL-1 and LATE-DELIVERY-1 are in the spec on `claude/reliability-network-spec`, not in `docs/agents/owner-decisions.md` on master. They should be there before 1b cites them.
