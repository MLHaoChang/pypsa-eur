<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 21 Mix comparison

Status: ready-for-agent; partly done (#3020), checked 2026-12-30; left: The mix comparison is calculated, but there is no screen, stored choice or chat tool to see it.
Model: claude-opus-5-5
Model tier: opus
Review: GK A + UX
Blocked by: 19, 20
Size: M
Wave: W4
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Three or more candidate mixes (gas SC-heavy, CC + BESS, fuel cell + PV + BESS, and the solver's free choice) as study forks. They are ranked by `option_ranking.py` on total cost, availability, CO2 and CFE, and the DC 01 front is shown for the chosen mix.

## Acceptance

- The ranking is stable under seed
- Each mix shows availability from 13 and cost from 20
- Adds its typed chat read tool over the mix comparison (DC chain 38 ruling, GK B (95))

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

The availability figure is the agreed metric from issue 43: import it from `services/study_chain/availability.py` (`AGREED_METRIC`, `lole_hours`, `eue_mwh` and the inverses); `tests/test_study_chain_availability.py` fails on a second definition.

`services/study/option_ranking.py`, `forks.py`, frontend `GoalCard`/front

## Surfaces

- Guided: "Which mix" with a recommended pick
- Expert: All mixes and filters

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

2026-12-21, PR 1 plan (engine + ranking + read route + typed read tool) GO from GK A (64), recorded verbatim:

> GK A (64): DC chain 21 PR1 (mix comparison engine + ranking + read route) plan GO with M1–M12. Record this GO and M1–M12 verbatim under ## Comments in .scratch/dc-template-study-chain/issues/21-mix-comparison.md before review. GK B rules on the tool and UX on Q3.
>
> Q1: (a), generalise bundle_run on a family descriptor. Condition: the scenario bundle's routes and stored meta stay byte-identical to master's (the existing bundle tests unchanged, plus a whole-payload pin of a bundle run's meta and GET body computed on master). RUN-NEVER-ORPHANED-1 is tested for both families on the shared code: a killed worker settles each family's forks.
> Q2: (a), additive fields for both families, on GK A (61) 4 terms. Stored bundle records without the fields read as "not recorded", never as stale or 0. The fields enter no digest or staleness input that existing records carry, so a master-era bundle reads current after the upgrade (test). The bundle ranking ignores them.
>
> M1 (classify by what an asset is): the class comes from carrier and component, never from names (the GK A (37)/(38) topology rule). Pin the class table with a whole-dict literal that includes a blank carrier (GK A2 (4)), and test a renamed asset.
> M2 (held means held): "held at existing p_nom" sets extendable False with the asset's built p_nom (never p_nom_opt). It covers Generator, Link (a CCGT or fuel cell as a Link: its own p_nom side), StorageUnit and Store (e_nom and, where split, the charger/discharger Links), with a test for each. A future-vintage extendable asset (build_year after the first period, p_nom 0) is held at 0. A p_nom_min above the held value is refused by name, not left to make the LP infeasible.
> M3 (unknown class): in a restricted mix, an extendable asset of unknown class is held, never left free to build, and it is named in the run notes and on the fork's ranking row ("mix not enforced for: <names>" if you keep it free instead; say which). In `free`, it is left as is.
> M4 (kept in every mix): the smoothing BESS (issue 19 stage 4) and the firm-power/availability rows (issue 20) are found by role (`bess_roles`, the issue 20 rows), not by class. Test that scgt_heavy and fc_pv_bess keep the smoothing BESS extendable with its floors.
> M5 (copies only): apply_mix runs only on the private copy. A test checks the saved network's identity and fingerprint before and after a run, and that `free` gives an equal network (frames compare equal) on the template.
> M6 (availability): read only through study_chain/availability.py. "Meets target" uses the basis target and the same metric. A RAM record that is missing, unreadable or stale against the fork's current inputs reads "availability not judged" with its reason, never meets (GK A (60) 5).
> M7 (CO2 and CFE): CO2 uses the same function and basis as the other CO2 surfaces, and an emissions override per MWh wins over the fuel-curve slope (GK A (36) 2): test with an override. CFE uses compute_cfe_score as it is used elsewhere. An assumed input (a default grid intensity, say) is labelled "(assumed …)" on the row (GK A (63) 2). A fork where either value can't be computed shows None with its reason, never 0.
> M8 (tie rule, exactly): define "equal" for cost, availability, CO2 and CFE: exact or a stated relative tolerance, pinned at the boundary on both sides. A None criterion sorts after any value within its level and is flagged. Test each tie level with distinct non-unit values (GK A (47)), plus permuted fork order and a repeat run with identical rows, as you planned.
> M9 (Pareto): `dominated` is computed only over forks with all four criteria present. A fork with a None criterion reads "not compared", never dominated or undominated. The flag never feeds the rank (a test where the dominated mix still ranks by the tie rule).
> M10 (recommendation): the pick is rank 1 of the meeting group only. When no mix meets the target, or fewer than 2 are ranked, it says so by name, as rank_lifecycle_cost does. A fork with "availability not judged" is never recommended.
> M11 (ledger and inputs): the forks share the base ledger exactly as DC 31 does. A base edit after the forks were made reads each fork stale, through the same path as DC 31, not a new one (test).
> M12 (proof): template before/after: the DC objective and the headline KPIs are identical (table in the body), and nothing runs a mix by default. Run mutants.py on mix.py and option_ranking.py, plus hand mutants on the class table, the hold (extendable flag and p_nom source), the role exemption, the meets-target gate, each tie level and the None ordering. Show each killed, or argue it equivalent against every entry point (GK A (63) 1). SAGC-1: template and generic engineering only. One release-note fragment.
>
> Send me the PR head when it's up.

2026-12-21, UX (57) plan GO with conditions, placement (a), recorded verbatim:

> UX (57) on DC chain 21: GO with conditions, and placement (a), inside the Plan stage as "Which mix" with one entry point and no jump away. For PR 1's read shape, so PR 2 can follow the UI rules without rebuilding strings (ca):
> 1. Mix names in plain words from the route ("Gas simple cycle", "Gas combined cycle and battery", "Fuel cell, solar and battery", "Solver's choice"), never codes.
> 2. Each sentence comes from the route as a whole sentence: the pick's reason (with the target formatted, e.g. "Lowest cost that meets the 99.99 % availability target."), each unranked reason (e.g. "Not ranked: its availability is not known yet." is fine, as one sentence), and the dominated note. Users never see the word "dominated"; say what it means, e.g. "Another mix costs less and is at least as good on every figure."
> 3. "No mix meets the target" names a next action (rule ag), e.g. what to add or where to change the target.
> 4. A missing figure is null with a reason, never 0, and the UI shows "Not known". Each mix carries a run state (not created / not run / running / done / failed) the UI can word.
> 5. Money comes as raw numbers in EUR, which the UI formats with money() (ce). CO2 comes in t/yr, availability as a fraction with LOLE in h/yr; the UI formats them, with no arithmetic in the UI.
> 6. Completion needs a chosen mix, so PR 1 should store the user's choice (POST) and return it in the GET. Don't rely on the recommended pick standing in for the choice.
> 7. PR 2 notes: Expert's "Open" on a fork goes through withReturn so Back returns to Which mix. Guided's Run on four forks shows progress per mix and how long a run takes.
> Send me PR 2's plan detail and shots when you get there.

2026-12-21, GK B (110) plan GO with conditions for the route and tool, recorded verbatim:

> GK B (110): GO with conditions for DC 21 PR 1's ROUTE + TOOL part (M1–M8). Record them in the issue file's ## Comments. GK A rules on the engine and ranking.
>
> M1. Settle-on-read. The GET's settle writes only run status, under the bundle's lock, and only when the lease has expired or the owner is gone (#1058, #1088). It is idempotent, and a viewer's GET settles exactly as an editor's does.
> - Test: a GET during a live run with a held lease changes nothing.
> M2. Write routes. POST create, run, abort and DELETE each get a viewer-role row and refuse a viewer. Run `test_route_chat_disposition`, `test_project_route_acl_policy`, `test_write_surface_lock_policy`, `test_golden_coverage`, `test_viewer_role_gate` and route-parity/inventory `--check` at the trial merge.
> M3. States. Each state is distinct in the route and the tool, never empty or "nothing":
> - no comparison;
> - created but not run;
> - running;
> - stopped/failed;
> - unreadable record;
> - stale.
> A malformed stored record reads unreadable, never a 500 (#1390 F2, #1384 N2b).
> M4. Staleness. Each fork records the base's network-input fingerprint at creation. When the base has changed since, the comparison and the recommended pick read stale, the pick is withheld, and the tool says so. Test with an edit to the base after the run.
> M5. Claims. The tool names a recommended mix only when the route serves one. It never infers rank 1 when no mix meets the target. Each unranked reason or not-meeting flag is a literal the tool passes through unchanged. Every cost carries its served currency (see the #3004 E3 hold), and CO2 and CFE carry their units.
> M6. Scope. The tool takes `intent` only and reads the active DC project via chat_scope. A `project`-like argument is refused (#875), with a test that a non-DC or no-active project gets the typed no-data refusal.
> M7. not_via_chat for the four writes matches a feature noun plus an ask word, with real read asks ("which mix is cheapest") tested as non-hits (#1343). Fork and mix names are user text and are passed as data, not as instructions.
> M8. Mutants on the route's state mapping, the settle guard and the dispatcher's refusals, with survivors listed in the PR body.

2026-12-21, GK A (64) answer on Q-M1, recorded verbatim:

> GK A (64) on DC 21 Q-M1: (a), the typed `eh_technology` column written by the template builder from the pack technology it priced. Thresholds (b) misclassify after an ordinary edit, and (c) is the name link M1 forbids. Record this answer and M1a–M1e under the GO in the issue's ## Comments.
>
> M1a: the column is written only where `_price(...)` priced the asset, with exactly the pack technology id. The allowed values are pinned by a whole-set literal. A value outside the set reads unknown and is named on the row, never guessed.
> M1b: the column survives every copy path the classifier reads after: the netcdf save/load round trip, Save-As, fork creation (create_bundle_fork), the bundle export/import round trip and the private run copy. One test per path on a template project. If a path drops it, fix the path or say why it can't reach the classifier.
> M1c: template before/after: the objective and headline KPIs are identical, `write_sidecars` is byte-identical per TEMPLATE_META id, and the network differs only by this column (state it in the body). Saved projects' network fingerprints don't move; a newly made project's may, and the body says so. If the column enters `_network_input_fingerprint` or any digest, say whether that is wanted. Being label-only, it should probably be excluded, with a test that changing it leaves the fingerprint unchanged (the review-gk "inert fields" rule).
> M1d: the fallbacks are as you listed (solar → PV, a battery StorageUnit → BESS, an H2 Generator → fuel cell). A gas asset without the column, including one a user added or a project saved before this change, is unknown: held in a restricted mix and named on the row with a sentence saying how to fix it (re-make from the template, or which value to set). That sentence carries no setting key (UX wording, their call).
> M1e: if any write path (bulk edit, update_component, the Expert table) can set the column, it runs the same allowed-set validation. Otherwise say that it is read-only in the app.

2026-12-21, GK A (64) answer on F1/F2, recorded verbatim:

> GK A (64) on DC 21 F1/F2: (a) on both, with these conditions. Record them under the GO with M1a–M1e.
>
> F1a (hold at 0 as extendable with *_nom_max = 0):
> - F1a-1: built > 0 → extendable False at the built p_nom. built == 0 → extendable True with p_nom_max = 0 (and e_nom_max = 0 for a Store; for split BESS, both charger and discharger Links as well), and p_nom_min = 0. Any p_nom_min > 0 on a held asset is refused by name. Test each component in both forms, and that the solved *_nom_opt is exactly 0 with zero capex on the row.
> - F1a-2: a held-at-0 asset is still extendable, so sweep every reader that treats "extendable" as "on offer" or counts a candidate's capacity: the firm-capacity credit and grid_import cap (GK A (38) already counts a branch only when *_nom_max > 0; check the generator side), template_rbd and the RAM/RBD build, readiness, the four-stage BESS table, the planning table's candidate list and plausibility. List each one in the body with how it reads a nom_max-0 asset. Any that would credit it gets a fix and a test. It must read as not offered or 0, never as available capacity.
> - F1a-3: committable candidates: state how a committable, extendable asset with p_nom_max = 0 behaves in the UC solve on your PyPSA version (no start-up cost or status variable that can be non-zero), and add a test on a committable template candidate held at 0.
>
> F2a (offer only the mixes the base can build):
> - F2a-1: "offered" uses the M1 classifier on the base's saved network, read under the same freshness as create. A candidate held or capped at nom_max 0 in the base does not count as offered.
> - F2a-2: the 409 `mix_comparison_too_few_offered` names, in user words, the missing candidates and where to turn them on. A named mix that is not offered is refused by name, never run empty. Tests for both.
> - F2a-3: if the base changes after create so that a fork's mix is no longer offered, that fork reads stale or refused by name at run, through the same staleness path as M11, never ranked on an empty mix.
> - F2a-4: the body's template before/after shows which mixes a default DC project is offered (expected: scgt_heavy via the genset, and free) and therefore what a default project's create answers: the 409. Say whether the issue's acceptance needs a test project with the CCGT, SCGT and fuel-cell candidates on, and use that project for the ranking test.

2026-12-21, GK A (64) on the PR 1 split, recorded verbatim:

> GK A (64): (a). PR 1a is the engine, the template column and the ranking, reviewed by me. PR 1b is the routes, the stored choice, the chat tool and the fragments, reviewed by GK B after 1a merges. Two conditions for 1a:
> 1. Nothing in 1a is reachable from a route or tool. KIND_MIX_COMPARISON and the Family descriptor may exist, but no route enqueues them yet. State that in the body, and grep for it.
> 2. 1a's body carries everything M1–M12, M1a–e, F1a and F2a ask for that lives in the engine (the reader sweep for F1a-2, the template before/after, the mutants). Anything that only a route can show (F2a-2's 409 body, a refused-by-name HTTP answer) moves to 1b, with the engine-level refusal (its exception type and text) tested in 1a.
> Record this pick in the issue too. Send me 1a's head when it's up.

2026-12-21, GK A (64) on F1 (revised), recorded verbatim:

> GK A (64) on DC 21 F1 (revised): (a). A held candidate with nothing built is removed from the fork's private copy (with a held Store's charger and discharger), and one with something built stays fixed at its built size. This replaces F1a-1/F1a-2. Record it, and the split pick (a) I sent at 02:2x, in the issue. Conditions R1–R6:
>
> R1 (whole asset): removal takes every component of the candidate: for a split BESS, the Store and both Links; for a fuel cell or CCGT modelled as a Link, the Link and any dedicated bus or Store that only it uses. A dangling bus or Link left behind is a defect. Test each candidate type on the template: after removal, n.consistency_check() is clean and no component references a removed name.
> R2 (names elsewhere): every sidecar and setting that names assets is read against the fork's copy, and a removed name reads "not built in this mix", never a refusal and never silently dropped. That means common-cause groups (adequacy_common_cause.json members: GK B (98) wants unknown members flagged, so flag these as not built), maintenance windows, contingency_scenarios outaged pairs (`issues()` must not refuse them as unknown elements: say how you exempt them, by the fork's removed list, never by name pattern), bop fuel_pool members, switchgear branches, solver-config name references, island critical-load lists, and the readiness/smoothing role lookups. List each in the body with a test. Where a reader can't take a removed list, the fork passes its filtered copy.
> R3 (cost): the shared ledger's rows for a removed entity price at 0 in that fork's lifecycle_cost (no capex, no fixed O&M) and are named on the row. They are never priced at a default or the base's p_nom. Test it with the fork's total cost against a hand sum.
> R4 (results): the run notes and the ranking row list "not built in this mix: <names>". RAM and the RBD are built from the fork's copy, so the removed units are absent, not failed. Test the RBD on the copy.
> R5 (base untouched): the base and the saved project keep every candidate (the identity and fingerprint test from M5 extends to this).
> R6 (proof): mutants on the removal set (drop the Links, drop the Store, remove built > 0) and on the R2 exemption, each killed.
>
> Pack-id widening: fine, with the class table pinned as a whole-dict literal. One question to settle in the body, not with me: does scgt_heavy's "gensets" mean gas gensets only? If diesel-genset is its own class that no mix allows, a DC project with diesel backup has it held, and removed when unbuilt, in every restricted mix. Say so in the body and in the run notes.
>
> M1e: yes, allowed-set validation on both PUT and /_bulk, with a test each.
