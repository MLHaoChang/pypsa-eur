<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-13c: three readers still take a refused outage basis as forced or usable data

Status: ready-for-agent
Type: implementation
Priority: P3
Group: R5
Blocked by: 13b
Gated: yes
Review: GK A
Source: GK A (62) plan GO on LG-13b, condition E6 (2026-12-19).

## Problem

LG-13b makes every adequacy engine, the reserve margin, the critical-feeder rows and the RBD refuse an outage-rate basis outside FOR/EFORd, through `occurrence.basis_refusal`. `services/adequacy/sweep.py` (the Class-B per-Link forced-outage sweep, around `meta["q"] = float(row["rate"])`) still builds a forced-outage scenario for a Link whose resolved basis is, say, "EAF". It carries that EAF-type value as the scenario's forced `q` and its `basis` in the meta. It skips only `source == "missing"`.

Two more readers do the same; the LG-13b review (mp-code-review) found them:

- `services/results/grid_risk_production.py::_outage` reads the PoC import Link's resolved `rate` as a forced `q` for `expected_outage_loss` (the island and N-1 lines), with no basis check.
- `services/adequacy/eh_readiness.py` (`outage_scan`, around the `finite(rate) and finite(mttr)` test) counts an asset with a refused basis as having usable outage data. So readiness says the data is there while every engine refuses it by name.

## Why not in 13b

What "refused" should mean in each of them is a design choice, not a gate edit. The options are: skip the Link like missing data, with a sweep note naming the basis; run the scenario but report no probability; or refuse the sweep by name, as the engines do. Each changes what the sweep table shows.

## Acceptance (draft)

- A Link with basis "EAF", "EUOF" or "EFOR" never yields a forced-outage `q` in the sweep or in the grid-risk lines, and each names the Link and the basis.
- The readiness scan does not count a refused basis as usable data, and names it.
- FOR, EFORd and unset Links sweep exactly as today.

## Comments

GK A (63) triage, verbatim:

Pick: per-case refusal by name. Never refuse the whole sweep, never run without a probability, and never fold into "missing".
- Refusing the whole sweep would let one EAF Link block every valid Link. GK A2 (4) says a contract error in one case reads "unknown" for that case only.
- Running without a probability costs a solve per Link, and a q-less row would go through criticality ranking, occurrence_per_year and zero_reason, which is a lot more surface.
- Skipping like missing hides the cause. GK A (60) 5: every consumer surfaces the same named reason.

Conditions:
C1. sweep.py `class_b_contingencies`: a Link where `occurrence.basis_refusal(row)` is not None builds no contingency. It is not counted toward MAX_CLASS_B_LINKS and is never solved. It is returned on its own list `basis_refused: [{"name", "basis"}]` (or an equivalent second return), carried on the class-B sweep result, and surfaced wherever the sweep rows are shown or persisted (FMEA/report payload). The text reads "not evaluated: outage-rate basis 'X' is not FOR or EFORd" and reuses the occurrence module's wording/hint (BASIS_REFUSAL_HINT). It never reads "no outage data". Name each consumer of the sweep result in the plan.
C2. Apply the GK A (38) wording rule: the new key appears only when the list is non-empty, so sweep output on a network without a refused basis keeps master's bytes. Pin this with a whole-dict literal or a hash computed on master.
C3. grid_risk_production `_outage`: a refused basis returns a distinct named outcome, never (None, None) like missing. The island and N-1 `expected_outage_loss` lines read not evaluated, name the PoC Link and the basis in their missing/needs entry, and never produce a figure. Test each of the two lines.
C4. eh_readiness `outage_scan`: a refused basis is not counted as usable. It goes into its own named entry (class, name, basis), separate from the plain missing list, because "enter a rate" is the wrong fix when the basis is the problem. The counts drop it from "with data". Check every reader of outage_scan's tuple (the readiness card and the chat tool) for what text reaches the user, per GK A (62) ruling 2.
C5. One predicate: all three readers call `occurrence.basis_refusal` and never re-implement the VALID_BASES check (GK A (44): the same predicate the consumer acts on).
C6. Tests, written first and shown red on master: for each of EAF, EUOF and EFOR, each reader gives no q and names the Link and the basis. A mixed network (one FOR Link, one EAF Link) still sweeps the FOR Link with exactly master's row, compared ==. FOR, EFORd and unset are byte-identical to master in all three readers. In the PR body, list hand mutants per guard (drop the basis_refusal check in each reader) and which test kills each.
C7. CONFIDENTIALITY (SAGC-1): use generic engineering wording and fixtures only.

GK A (63) plan GO, verbatim:

GK A (63): LG-13c plan GO, with conditions G1–G6 on top of C1–C7. Record them verbatim under `## Comments` in the issue file before review.

G1 (outage_scan 3-tuple): grep every unpacking of `outage_scan(` across backend, tests and smoke, and list each one in the PR body. A 2-name unpack of a 3-tuple raises, so there must be zero left. If any caller outside eh_readiness/eh_setup/the readiness card exists, it gets the same named surfacing or a stated reason why it needs none.
G2 (new suggestion kind "outage_basis"): check what consumes `suggest_eh_setup` suggestion kinds: the frontend switch, any kinds manifest or allowlist, and the tool-inventory/route-parity checks. An unknown kind must not be dropped or rendered blank. If a consumer drops unknown kinds, either reuse an existing kind that renders its text, keeping the basis-specific wording, or say so and we route the UI part. Run `smoke/assistant_inventory.py --check` at the trial merge.
G3 (grid-risk need target): confirm that the `outage_rate_basis` field the need targets exists on Links in the typed schema/editor, so the "fix it" link lands on a real field. If it doesn't, target the Link and say "outage-rate basis" in the text. Test that the island and N-1 lines each read status missing with no figure under a refused basis, and that the N-1 line with one FOR and one EAF transformer gives no partial figure.
G4 (frontend): agreed, the FMEA worksheet UI is out of this PR. Before review, file it as its own issue under `.scratch/` (FMEA worksheet shows `sweep_basis_refused`, UI area) and name it in the PR body. Until it lands, the worksheet loses a wrong row with no notice there. That is acceptable only because the EH study report, the readiness card and the chat setup tool all name the Link. Say this in the PR body's skipped-and-risks section.
G5 (persisted run evidence): the run-evidence section stores `basis_refused` verbatim. Readers of old records, which have no key, read as today. Pin a record without the key, and pin the evidence bytes for a FOR-only network against master.
G6: the reason text comes from one constant or helper shared by sweep, report note, readiness and setup. Don't keep four f-strings (GK A (60) 5: the same named reason everywhere).
