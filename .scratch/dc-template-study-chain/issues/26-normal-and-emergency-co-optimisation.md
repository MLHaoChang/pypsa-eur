<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 26 Normal and emergency co-optimisation

Status: done — engine #2946, wiring #2984, read route #3005, Results card #3013
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 22, 23
Size: L
Wave: W3
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

A two-stage problem on shared capacities. The normal dispatch runs on the time base, and corrective dispatch runs under each contingency scenario: grid loss, largest-unit trip, fuel interruption, common-cause group from 15, each weighted by frequency. The output is lifecycle cost and availability per mode. Emergency mode is no longer only a re-solve on fixed capacities.

## Acceptance

- Capacities chosen with emergency scenarios cover each scenario's critical load (test)
- The per-mode cost split adds up
- A contingency without a feasible corrective dispatch counts expected shortfall

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/solver/contingency_dispatch.py`, `operational.py`, `island.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

**2026-12-18 audit (still open).** No PR yet. Missing: `services/solver/contingency_dispatch.py` (two-stage normal plus emergency co-optimisation), the per-mode cost split, and expected shortfall for infeasible contingencies.

## Comments

GK A (62) plan GO, 2026-12-19, for the slicing (PR1 GK A engine `services/solver/contingency_dispatch.py`; PR2 GK A wiring: SolverConfig field, solve-chain wrap, scenario builders, fingerprint test, template before/after; PR3 GK B read route) and for PR1. Conditions recorded verbatim:

> - (a) π_s = f·D/8760 expected-value weighting: agreed. It is the risk-neutral reading of "share of the year in s", and a max-over-t criterion is N-1 security, which scuc already covers.
> - (b) Copper plate in stage 2: agreed for PR1, disclosed in the docstring and in `result()` (see G6). Kirchhoff can come in a later PR if a case needs it.
>
> G1. Refusals. Add a named `ContingencyDispatchError(ValueError)` in the module, raised by name, naming the scenario and field (GK A (61) 2, GK A (57) 2). Validate everything up front:
> - f, D and voll finite and > 0 (NaN and inf refused)
> - f·D < 8760 per scenario, and Σ_s π_s < 1
> - unique scenario names
> - an outaged element exists in n and is a Generator, StorageUnit or grid_import Link; any other component is refused by name
> - critical_loads non-empty and every name in n.loads
>
> Test each.
>
> G2. Reuse what exists:
> - import links through `services/solver/adequacy._grid_imports` (eh_role == "grid_import", not a new role string)
> - voll passed in by the caller (cfg.voll in PR2), with no new default constant
> - `wrap` follows `scuc._wrap_with_scuc(network, user_fn, cfg, log_queue=None)` unless you state why not.
>
> G3. Storage energy row: d_s·D_s / efficiency_dispatch ≤ soc[u,t]. Add a hand case with η < 1. The docstring states that soc[u,t] is PyPSA's end-of-snapshot SOC.
>
> G4. Weighting: w_t is exactly the weighting PyPSA's objective uses (snapshot_weightings.objective). A multi-period network is either weighted by the investment-period objective weighting too, or refused by name in PR1. Hand cases use w ≠ 1, so a dropped weight is caught.
>
> G5. The normal stage is costed for the full year, not (1−Σπ). This keeps identity, so say it in the docstring and in result(): event hours are costed on top of normal operation.
>
> G6. Coverage is economic. result() names each scenario as covered (shed 0) or as its ES. It discloses that coverage holds only while π·Σw·voll exceeds the avoided capacity cost, that the network is copper plate, and that the elements stage 2 does not dispatch (Stores, non-import Links) are "not modelled, not credited" (GK A (56) 3). Add a hand case with low voll where the diesel is not built and ES > 0. It kills a hard-cover mutant.
>
> G7. Split: normal comes from n.statistics independently, as you planned. Each emergency_s is checked against its own hand number, not only the sum.
>
> G8. Identity: with no scenarios, the model's variable and constraint names and the objective (value, and coefficients where cheap) equal plain optimize. wrap(user_fn, []) calls user_fn exactly once with the original arguments. Use a spy that records what it received, never a stub that ignores its arguments (GK A (61) 1).
>
> G9. Mutants: run mutants.py on the module, and hand-mutate each validation guard and each coefficient (π, D, η, w, the voll term). The PR body lists every survivor with a killing test or an equivalence argument. "Reachable only under a fixture we don't have" is not equivalent (GK A (59) 2).
>
> G10. Size: the docstring states the stage-2 variable count (scenarios × (gens + storage units + imports) × snapshots). PR2 bounds it: it refuses above a named cap, or aggregates, with a test.
>
> G11. One rule decides what is out: the scenario's `outaged` set. `kind` is a label only, so grid_loss does not zero imports on its own. PR2's builders fill the set. Test that a grid_loss scenario that does not name an import keeps it.
>
> PR2 reminders (no GO yet, send its plan):
> - The new SolverConfig field is inert when off and enters `_network_input_fingerprint` and the IC digest only when set, appended so existing digests stay byte-identical, with a pin test.
> - schemas.py waits for #2917.
> - The persisted result carries G6's disclosures.

DC 26 PR1 (session_01G7qCujFgDt9CWREaRYZJjP): engine module `services/solver/contingency_dispatch.py` and its hand-case tests; not yet wired into the solve path.

GK A (63) PR2 plan GO, 2026-12-19, recorded verbatim:

> DC 26 PR2 plan GO as planned, one PR, with the split point you named (the common_cause builder moves to PR2b if the PR goes over 1,500 lines). Before review, record this GO and D1–D9 verbatim under `## Comments` in the issue file.
>
> Answers:
> - Cap: 2,000,000 is accepted as `MAX_STAGE2_VARIABLES`. The count must be the real one, though (D3).
> - fuel_interruption: piped gas only is accepted. Classify the participants explicitly by known kind. A participant whose `bop.fuel_kind` is unknown or unreadable is never silently counted as riding through: refuse by name and ask for an explicit `outaged` (GK A (42): an unknown kind keeps the conservative value).
>
> Conditions:
> D1 (N1): the failing test first, red on master. The import price reads the same active, non-slack set that `participants()` uses. Assert the LP row coefficient and result()'s emergency cost both, and add a hand mutant that drops the active filter and is killed. Standing ruling GK A (62) 4.
> D2 (fingerprint/IC): your plan is accepted. The field is inert when empty: there is a pin test against values recorded on master for `_network_input_fingerprint` (plain and exact) and the IC digest. The pins are literals, never the same code run with the field monkeypatched to None (GK A (32) W1). When the field is set, the resolved inputs (scenarios, outaged sets, f, D, critical loads, plus the common_cause β/λ/MTTR sources) are hashed. Moving the sidecar's critical-load flag or a RAM rate moves the digest. Name the reader of each value that comes from outside the network and the config, and test that each one moves the digest.
> D3 (G10): `stage2_variables` counts exactly what the builder adds. A test on a small network compares it with the model's real variable count before and after the wrap (==). Tests at the cap and at cap+1. The refusal happens before any variable is built.
> D4 (schema): every float in an entry (frequency_per_year, duration_h, and β/λ when given) is Finite and > 0 in the pydantic mirror, and also in `issues()` for config that arrives outside pydantic. Unknown entry keys are refused (extra=forbid). Test inf, NaN, 0, negative, a bool, and an unknown key.
> D5 (refusal text): `ContingencyDispatchError` reaches the user by name at every handler on the solve path: the solve route, the chat solve tool, the sizing/loop runners that call build_lp_chain, and the study runners. No handler maps it to a generic "solve failed" or to another error kind (GK A (62) 2). List the handlers in the PR body, and test the route and one runner.
> D6 (critical loads): an unreadable or missing island sidecar while the field is set is a named refusal, never "no critical loads" (GK A (48) G4-2). A named critical load that is not in n.loads, or not active, is refused by `issues()` and never dropped.
> D7 (persist): old run records without `contingency_dispatch` read as today, pinned. The stored scope carries every G6 disclosure in full, with no summary or count, and the stored per-mode split sums to the total exactly.
> D8 (levers/routes): if the field is exposed as a run-profile lever, a settings route or a chat-editable setting, run `test_harness_run_monitor` and the route/inventory checks from review-gk.md at the trial merge. If it is not exposed, say so.
> D9: G9 mutants plus the hand mutants you listed: the N1 filter, the cap, each builder's filter, the explicit-outaged-wins rule (G11) and OFF_WHEN_FALSY. List the survivors with a reason for each. Generic engineering fixtures only, citing the public SAGC (May 2026) at most (SAGC-1). Release-note fragment.

DC 26 PR2 (session_01G7qCunUvXXPzjNkWw3JyzX), branch `claude/dc26-pr2-contingency-wiring`: wiring built to the GO above. Template before/after (`03/fc_table.py`, field off by default): all ten eh_datacenter / eh_datacenter_staged rows are identical on master e2c64f67 and the branch (objective 32.7405 / 58.3063 MEUR at template prices). Opt-in illustration, eh_datacenter with one grid_loss scenario (1/yr × 8 h, voll 10,000): normal cost unchanged at 32.7405 MEUR, emergency 0.0394 MEUR, covered, nothing extra built.

DC 26 PR4 (session_01G7qCuiw2JRRktXFMm7sN6M), branch `claude/dc26-pr4-contingency-card`: the Results › Summary card for GET /api/results/contingency_dispatch.

UX (57) plan GO, 2026-12-21, with conditions: placement under ScucResult in both modes with the Expert-only settings link; hidden when off; "Not recorded" for nulls, covered null never "No", no sums in the UI. Scope texts are served by the route as whole plain sentences (no engine words), and the not-modelled lists as a plain label plus names. Read error: "The normal and emergency events could not be read. Try again in a moment." Truncation: "Showing the first N of M <things>." with the route's counts. Title "Normal and emergency events". Sentence-case headers with units; weight gets a plain name ("Share of the year (%)"); common-cause fold uses words with the symbol in brackets.

GK B (110) plan GO, 2026-12-21, recorded verbatim:

> P1. Currency. The route serves no currency, and money(v,'EUR') is the defect #3004 was just held for (E3). Every cost figure (normal, emergency, total, per-event cost, voll per MWh) takes its currency from the project's existing currency source, the same one the other result cards read.
> - If no existing source covers the objective's money, have the route serve `currency`. That is a backend change; add a route test for it.
> - Test: a non-EUR project renders that currency, and EUR appears nowhere.
>
> P2. Out of date. read() serves no stale flag. Name the source of "out of date" (it should be SCUC's, not a new one) and test that the figures are hidden when it fires.
>
> P3. Types are checked against the server's own shape. The Vitest fixture is generated from (or checked against) a real `contingency_dispatch_view.read` output, not hand-written. Include `objective`, `critical_energy_mwh_per_yr`, `time_base_h` and `common_cause` in the type even where the card does not show them.
>
> P4. Scaling. State whether `availability` is a fraction or a percent, from the writer in services/solver/contingency_dispatch. Test that a value renders correctly, e.g. 0.9995 → 99.95 %. Every value prints with its unit: MWh/yr, h, 1/yr.
>
> P5. Your null → "Not recorded", covered-null, truncated and served-total tests are accepted as planned. The card makes no claim the route does not serve; for example, an event's "covered" reads only the served boolean.
>
> P6. Run at the trial merge: `assistant_route_parity.py --check`, `assistant_inventory.py --check`, `assistant_control_matrix.py --check`, and the not_via_chat tests for the changed fragment.

GK B (110) GO for the PR4 backend delta (plain sentences, labels, counts in `contingency_dispatch_view.py`), adding P7–P10, recorded verbatim:

> P7. A plain sentence says only what the stored text says. A fixed sentence served whenever the key holds "a non-empty string" would claim "flows not modelled; one node" even after the engine's scope changes.
> - Key each sentence on the engine's stored text: an exact match on the engine's own constant, imported rather than copied, or on a structured field.
> - Any other text gets sentence None, and the UI shows the raw stored text instead of "Not recorded". The raw text was stored, so it is not missing.
> - Tests: the engine constant maps to its sentence; a changed text gives None; a non-string gives None.
> - time_base: N comes from a finite served `time_base_h`. Test N = 8760 and N ≠ 8760, and check that the sentence matches what the `_per_yr` fields actually are in the engine. If they are scaled to a year, the sentence must not say otherwise.
>
> P8. Each list label matches the engine's selection. Cite the engine line that builds each not_modelled_not_credited list. "Connections other than grid imports" stands only if the engine leaves grid imports out of that list, with a test that a grid-import Link never appears under that label. Otherwise word the label after what the engine actually selects.
>
> P9. Counts. `total` is the true count of the readable items in the stored list, not the list length after the cap (ruling #1353). State how a malformed member counts, and make shown ≤ total hold. Tests: at the cap, at cap+1, and a list containing a malformed member. Also test that `truncated` is true exactly when some shown < total.
>
> P10. Weight header. "Share of the year (%)" stands only if the served weight is f·D/8760. If the engine divides by time_base_h or anything else, the header names that base. Cite the engine line and test with time_base_h ≠ 8760.
>
> Also run `test_contingency_dispatch_view.py` and the route tests at the head, and keep PR3's malformed-record test passing unchanged.
