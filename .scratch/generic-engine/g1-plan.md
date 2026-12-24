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
| eh_datacenter, _staged | connected | it_load | - | none stated: the site type proposes 3 h/yr for all load |
| eh_microgrid, _staged | absent (the tie is at 0) | hospital_load | - | 3 h/yr |
| eh_h2_hub, _staged | connected | process_load | hydrogen | 99 % |
| eh_ammonia_staged | connected | process_load | ammonia | 99 % |
| eh_concentrator_staged | connected | site_services | concentrate | 99 %; the site type proposes 3 h/yr for all load |
| eh_ipp_hybrid | connected_export | none | - | 97 % of what the baseline as first dimensioned would deliver without failures |

- **Critical is a fact of a Load only.** The electrolyser, the synthesis loop, the crusher and the mills are Links on a critical bus. By the bus rule alone they would all become critical. Today's readers count Loads only, and G1 keeps that.
- **Bought-in and lost product:** `__buy_nh3`, `__lost_nh3` and `__lost_concentrate` are Generators on the product's bus. `bought_in_counts` stays false.

## Two PRs

1. **1a, from the network, needs no other PR than #3121:** critical loads, grid, physical connection, generating plant, and the guard test.
2. **1b, needs #3098 on master:** products, goals and islanding, as the `Site`, `Product`, `Target` and `Source` of `integrated_design/contracts.py`.

**Guard test.** Per engine module, one small file stores the lines that name a template id, data centre, IT load or UPS (the lines themselves, trimmed). It reads code only: names and strings, no comments and no docstrings. A line that is not stored fails and is named; so does a stored line that is gone, and a stored file without a module. The modules are found by folder. One command writes the files anew. Left out: `site_facts.py`, the template folders, and the files marked **D** in `generic.md`. Descriptions per template, such as `run_profiles.py`, are stored like the others.

**Tests:** the table above for all nine templates; the generic site and an imported network; a project made before the `site` block; a tie that opens or closes by a time series; an export link with no import link; two connections of which one is open; a tag that is text; a product bus without a stated product.

## Answers, 22 December

**GK app (9), GO for 1a with conditions.** The guard test above is as it asked. The rest:

1. A goal the user has set wins (`reliability_goal.effective_goal`). The `site` block only names the default, or a goal that has no setting. Never two values for one goal.
2. `absent` is a statement. Without a tagged connection the grid is None.
3. The grid is found in the order of `select_import_links`: role, then `eh_poc` bus, then carrier.
4. A link built or retired in a later period, or with `active` False, changes the fact: one value per period.
5. Each fact carries its source: network, project, or the template as shipped today. A stored result pins a digest of the facts it used (#3119).
6. The module only reads, never raises on a damaged block, and logs no user content. The caller holds the lock or passes a copy.
7. A blank `physical_connection` is not stated.
8. `is_generating_plant` is compared with the function on `claude/generating-plant-reactive` now, and is that one function once both are on master.
9. For 1b: an older project falls back per fact, not per block. A key that is there and empty means "stated: none". Test: a project made between the two PRs.

**Planning lead (6).** One goal and one `Product`. 1b adds an optional field to `Product`, the contract per period; if it is given, it names every period of the site. Decision in issue 16, condition 10b, `claude/reliability-network-spec` @c1c02e98fa4c3a2ff2ddc901a8bfb3fb3bfbd92e. The three owner decisions come to master with #3044; 1b waits for that.

**P0 (6), agreed.** `Product.contract_by_period: Mapping[str, float] | None = None`, keyed by the period's name, in `contract_unit`.

- `Product` checks that each value is a number and the mapping is not empty. `Result` checks, once, that it names every period of the site, and that `contract` is the value of `site.periods[0]`.
- A contract of 0 in a period is refused, with the reason (planning lead). A product that starts in a later period would be a change of its own.
- `SCHEMA_VERSION` goes up. The JSON round trip is tested with the field set and with None.
- Built on #3119, or after it has merged: it changes `contracts.py` too.

**GK A2 (14), GO for 1a with conditions.** Closing the tie makes the site `connected` by itself. The change belongs in the list of what the user sees changed, because the island duty turns with it (1b).

1. The grid is a fact of each period. 2. A link counts as open when its size is 0, or when it carries nothing in every hour, both ways. One the solve may still build is `undecided`. 3. Unknown is not no: without any mark, critical and grid are None. 4. Links to the grid without a `physical_connection` text are reported by name as unknown. 5. `connected_export` needs power that can leave, tested for both directions of drawing. 6. A Load on a heat or cooling bus is a product only when the `site` block names it (1b). 7. The default goals keep the mark "assumed" wherever they are shown (1b). 8. Each fact is compared with the reader that exists, on all nine templates and the generic site. 9. The guard test fails on a new line with a template name.

## Built in 1a, chosen by me

- **A connection found only by its carrier is None.** The third way of `select_import_links` takes any AC or DC link, so also the site's own cables. The reason says that nothing is marked.
- **A line or transformer to the grid gives None,** since only links are read.
- **A marked bus counts as the grid only when it is the grid's alone:** it has a supply (slack left out), nothing of the site, and is not what joins two parts of the network. Else the grid is None with that reason. A link with the role `grid_import` settles it, by the end it brings power from.
- **One case stays open:** a marked bus that is the site's own, holds only a generator and has one link to the market. It reads as the grid, as `flow_service.untied_poc_buses` reads it too ("a generator there is the grid itself").
- **Links with a third end at the grid, and networks with scenarios, give None.**
- **Only a load's kind has a source** (project or template). Every other fact is the network's own.
- **An extendable link that has a size already is `undecided`** unless its lower limit is above 0, since the solve may leave it out.
- **`generating_plant` is None** while the site's only load is a link that the solve may still build or a load without a size, and when the site has no supply either.
- **Not in 1a:** the digest of the facts for stored results (GK app condition 5). It comes with the first stored result that uses a fact.
- **An electrolyser counts as a load,** also where its hydrogen comes back through a fuel cell. gridspine's rule does the same.
- **A network without PyPSA's own columns is not handled:** PyPSA always makes them.

## Built in 1b, chosen by me

- **The contract is the yearly amount of the product's Load,** as the mean rate over the modelled hours times 8760. Its source is `calculated`. A number in the `site` block could differ from the network.
- **A product without an amount in one of the periods is left out,** since `Product` refuses a contract of 0.
- **The goal for the hours short of all load is never proposed here.** It has a setting (`target_lole_h`) and its own reader.
- **`site()` is None when the periods have different grids.** `contracts.Site` has one word for the grid.
- **Not in 1b: whether the site must run as an island.** No engine reads it and `contracts.Site` has no field for it. It comes with its first reader.
- **`subjects()` says what a goal can be about:** electrical load, critical load, product, export, the site. Only what is known to be there, so an unknown grid gives no export goal. Heat is not among them until something states which load is one.
- **The critical load's 3 h/yr is proposed for the two microgrids only** (the hospital), as the table of issue 03 has it. Elsewhere it stood beside a looser goal the user had set for all load.
- **A delivery the project marks as a placeholder is no contract** (`growth_inputs` rows that are not set): the user entered years that the example has no amount for. `load_scale` rows name their loads in their value. The same for a product whose bus counts in another unit than the one stated.
