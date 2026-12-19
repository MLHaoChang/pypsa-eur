<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 73d Readiness shows a role the engines refuse

Status: done
Review: GK A
Blocked by: 73b
Size: S
Source: GK A (63) N2 on #2953 (DC 73b), non-blocking
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

`eh_readiness._bess_roles` reads each battery with `bess_roles.role_of`, and from 73b looks up whether a split
Store's role is derived with `store_role_source` inside `except ValueError: pass`. A split Store with an explicit
role that takes no smoothing while it is flagged `smoothing_tier` is a contradiction: the four-stage table, the BESS
floor rows and the adequacy Monte Carlo (walk and pocket supply) all refuse it by name. Readiness instead shows the
explicit role as set, with no gap, so the Site card reads as ready while every engine refuses the network.

## Acceptance

- Readiness names a contradictory split Store (a gap or a flagged entry, by name), never a set role (test)
- The Site card's battery-role row shows it (vitest), with UX's OK on the wording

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

UX (56), wording ruling (verbatim): GO on the logic. The store leaves its role group, counts as a gap, and keeps the same fix and "Set role(s) >" link. Change the wording, though: "until one of the two is changed" points at the smoothing marking, which no screen shows or edits (rules (af), (bl)), so name only the role. Match the 73b sibling ("It smooths the load, so…"):
- 1: "1 battery with a conflicting role: Tier BESS. It smooths the load, but its role does not, so the study stops until the role is changed."
- n: "2 batteries with conflicting roles: Tier a, Tier b. They smooth the load, but their roles do not, so the study stops until the roles are changed."
If exactly one role allows smoothing (load side?), end with "…until it is set to load side." / "…until they are set to load side." instead. Pin both counts in SiteCard.test.tsx, and assert the store no longer appears under its role. No shot is needed: it's a text change in an existing row. Send me the PR head.

## Delivery

Branch `claude/dc-73cd-store-role-contradiction` (one PR with 73c), after #2959 merged. `eh_readiness._bess_roles` catches `StoreRoleError` only: the Store's entry in `units` is None, it is in `missing`, and in `contradicted` (present only when non-empty; the payload otherwise equals master's, pinned by literals). A stale unknown role keeps the None/missing path. The Site card's battery-role row has its own sentence in UX (56)'s wording, with the same fix and "Set role(s)" link. Tests: `tests/test_mc_store_role.py`, `SiteCard.test.tsx` (both counts). Hand mutants on the readiness catch, the `contradicted` gate and the `units` reset: killed.
