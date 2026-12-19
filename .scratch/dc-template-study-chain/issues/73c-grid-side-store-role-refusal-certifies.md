<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 73c A refused Store role on the grid side still certifies the study

Status: done
Review: GK A
Blocked by: 73b
Size: S
Source: GK A (63) N1 on #2953 (DC 73b), non-blocking
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

From 73b the adequacy Monte Carlo's storage walk (`mc.snapshot_inputs`) refuses a split Store whose explicit
`eh_bess_role` takes no smoothing while the Store is flagged `smoothing_tier` (`bess_roles.store_role_source`,
ValueError by name). On the hub side that refusal stops the study. On the grid side, `eh_stages` (the grid-area
snapshot, about `services/adequacy/eh_stages.py:848-863`) catches every exception other than `OutageRateError`
and turns it into a v1 scope note ("grid-side snapshot refused (...) — its Links see an unbounded surplus"), so the
study still certifies on an unbounded grid surplus.

A contradictory role is bad input data, the same class as a bad outage rate, which that block already re-raises
(review of PR #55: falling back to an unbounded grid would certify on optimistic inputs).

## Acceptance

- A grid-side split Store with a contradictory role refuses the study by name, as on the hub side (test)
- Other grid-side refusals keep their current scope note unless triage decides otherwise

## Comments

Triage (coordinator brief): ready-for-agent, one PR with 73c/73d, on GK A (63)'s concrete acceptance.

GK A (63), plan GO (verbatim):

GK A (63): DC 73c+73d plan GO as one PR on your file allowlist, with conditions E1–E5. Before review, record this GO and E1–E5 verbatim under `## Comments` in both issue files.

E1 (73c, where the refusal lands): don't raise out of `freeze_fixed_plan`. A raise there fails the whole eh_study worker and loses every other stage. Route a grid-side StoreRoleError the way the hub side already does (eh_stages ~1186-1212): set the snapshot's `mc_error` to a named reason, e.g. "grid-side snapshot refused: <StoreRoleError text>", and never build the v1 unbounded-surplus scope note for it. MC certify and fmea_top then read `not_established` with that reason, and the other stages still run (GK A2 (4): a contract error reads unknown for its case only). If the code shape makes this impossible, tell me why before you build the raise.
E2 (scope of the re-raise): the GO covers StoreRoleError only. Including `OutageRateError` (and its subclass `OutageBasisError`) changes today's behaviour for outage-rate errors on grid-side Links, which is outside 73c. Either leave it out, or justify it in the plan reply with a test per class. Any other exception keeps today's note.
E3 (tests): the red-on-master test asserts the study-level outcome on two_grid_hub with the contradictory grid_b Store: MC certify `not_established` with the Store named, and no "unbounded surplus" note for that area. A plain synthetic ValueError still gives today's note; that test kills the mutant that widens `except StoreRoleError` to `ValueError`. The bess_roles test shows the contradiction is a StoreRoleError and an unknown role stays a plain ValueError (GK A (62) ruling 2: check every handler of the parent for the text that reaches users. The message is unchanged, so say so in the body).
E4 (73d): `contradicted` appears only when non-empty, and the readiness payload otherwise equals master's bytes (a literal or a hash computed on master). The detection catches StoreRoleError only, so a stale unknown role keeps today's None/missing path. Test both, and test that a contradicted Store is never listed with its explicit role in `units`.
E5: hand mutants on the except clause (E1/E3), the readiness catch, and the `contradicted` gate, each shown killed. The Site card text goes to UX (56) for their OK; I review only the backend and the type. Generic fixtures only (SAGC-1). One release-note fragment.

Send me the PR with its full head SHA when it's ready.

## Delivery

Branch `claude/dc-73cd-store-role-contradiction` (one PR with 73d). `bess_roles.StoreRoleError` (a ValueError subclass, same message) is raised by `store_role_source` on the contradiction; `eh_stages._grid_areas` re-raises `(OutageRateError, StoreRoleError)` (the OutageRateError arm is master's), and `freeze_fixed_plan` turns it into `mc_error` "MC snapshot refused: Store …", so MC certification reads not_established with the Store named and no unbounded-surplus note (GK A (63) E1–E3). Any other grid-side exception keeps its scope note. Tests: `tests/test_energy_hub_zonal_areas.py` (snapshot and certification, red on master), `tests/test_mc_store_role.py` (StoreRoleError vs plain ValueError). Hand mutants on the except clause (narrowed, widened to ValueError) and on the raise class: killed.
