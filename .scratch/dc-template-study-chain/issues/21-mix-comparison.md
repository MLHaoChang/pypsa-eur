<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 21 Mix comparison

Status: ready-for-agent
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
