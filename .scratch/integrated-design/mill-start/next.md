<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issues 28 and 27: state and plan for the next builder

22 December 2026, base master 0f35efbb1c. No product code is written and no PR is open. This branch, `claude/mill-start`, holds only this folder. The issue files are on `claude/reliability-network-spec` @47b2cfb9 (`.scratch/integrated-design/issues/27-*.md`, `28-*.md`); GK GridSpine (12) asks that the conditions below are copied into them.

GK GridSpine (12), session_01G7qCujzn3gxLA6b6KvCYQb: PLAN GO for both PRs, 22 December, with the 14 conditions below. UX (68), session_01G7qCujqkKtcD8jjoJiBoJm: GO on the words, and gives the verdict on the PR and its pictures.

## PR 1, issue 28: mill start

Plan:

- `pypsa-gui/backend/project_templates/eh_concentrator.py`: `MILL_START_METHOD` "dol" becomes "vfd", because of the sources on weak networks, not because of the 3 % limit; the ledger must say it that way. 150 MVA and 6 MW stay demo: no published value for a comparable mine connection was found. The engine's multiples (6, 3, 1) and power factors (0.30, 0.35, 0.95) stay "demo, assumed", and the row stays `assumed` even when it passes.
- `gridspine/static/motor_start.py`: a new function gives the dip of every method in `START_METHODS`. `UNIT_COLUMNS` and the restart table do not change.
- `grid_readiness._motor_start_rows`: a failed row names the remedy and the assumed data. `run_gates_concentrator.motor_start_of`: the same remedy in its detail.
- File an issue: the check reads `rvc_limit_pct` although a profile can set `rvc_limit_infrequent_pct`, and mill starts are rare (GK agrees; the stricter limit cannot give a false pass).

Design worked out from the code, not built:

- The function calls `motor_start_table` once per method: the method in use keeps the unit's `i_start_pu`, for the others it is cleared.
- The row's note is split into sentences at each "; " at the end (`_note_sentences`). UX wants the remedy directly after the result: the result ends where `short_circuit_power(source)[-1]` starts in the note.
- The methods with dip and verdict, and the list of assumed inputs, are fields in `row["motor_start"]`; the text is made from them.
- With "vfd" the template's gate `process.motor_start` should go from fail to **not evaluated**, not to pass, because the crusher and the flotation have no motor data; the restart gate likewise. `test_vfd_mills_beside_units_with_no_motor_are_no_evidence_never_a_pass` and `test_vfd_mills_restart` show it. The three mill rows go from warn to pass (assumed).
- Tests that pin the shipped "dol": `test_restart_fields.py` (four places) and `test_run_profile_concentrator.py` (the two "shipped" tests). They set "dol" explicitly and keep their assertions; new tests pin the shipped template.
- `eh_concentrator_staged/eh_template.json` is generated from the template (`write_sidecars`); `templateParity.generated.json` may change too (`smoke/template_parity_fixture.py`).

Conditions of GK GridSpine (12):

1. The unit's own `i_start_pu` applies to whatever method is set. With 6 stored, "vfd" still calculates with 6. If a unit has its own multiple, the remedy also says that it must be cleared or replaced. Test: apply the remedy as the text says, run the check again, get the value the text gave.
2. The remedy's figures come from `motor_start_table` itself with the method exchanged, not from a second formula. The tests use literals: 29.63, 14.55, 1.62.
3. The ledger names: the three sources, all from one manufacturer that sells these drives; that the 2010 paper speaks of SAG mills; that the quote on weak networks is about voltage source inverter drives, not every drive type; that the drive's cost and losses are not in the model.
4. The soft starter's dip carries the source's restriction (motor clutched and started unloaded), so it does not read as an equal choice.
5. Harmonics: a test on the shipped template that `harmonic_distortion` reads unknown and names the mills.
6. Ride-through: keep the demo values, but the note also says that a drive may trip on shallower dips than this curve, so the trips and lost tonnes can be too low.
7. The restart screen reads `start_method` too. Show `process.motor_start` and the restart gate in the before and after table, and correct "weak, so the motor-start check bites" in the fault level row.
8. Without a limit or a fault level there is no remedy and no "within the limit". One test each.

Words from UX (68), on a failed row only, directly after the result and before the method text:

- "Another start method would meet the limit of 3 %. Estimated voltage change: variable-speed drive 1.6 % (within the limit), soft starter 14.5 % (above), direct on line 29.6 % (above)." Those that pass come first; the method in use is marked "(in use, above)". One decimal, unless rounding would hide which side of the limit a value is on.
- None fits: "No start method meets the limit of 3 %. Estimated voltage change: ... A smaller motor or a stronger grid connection would lower it."
- Own multiple: "Direct on line uses the entered 5 × rated current; the others use default values."
- "Assumed data behind this result: start current and power factor, the limit, the fault level." Only what applies.
- "Within the limit" and the assumed items come from data fields, not from the text. A method without an estimate reads "soft starter not estimated", and then the text does not say "No start method meets the limit".
- Ledger note: "Chosen because the grid connection is weak. Drives with a voltage source inverter are well suited to weak networks (ABB, SME 2007, Preprint 07-024, p. 4). The motor size is a demo value; use the maker's data."
- The PR body and the release note say that the template's start method changed, with the voltage change before and after.
- One picture of the failed row in Guided and one in Expert, one of them dark, at most 800 px wide.
- Conditions 1 and 4 add words UX has not seen: the hint to clear the entered multiple, and the soft starter's restriction. Tell UX (68).

Sources, read on 22 December 2026:

| Source | Place | Quote | sha256 |
|---|---|---|---|
| Ahrens, Gonser (ABB), SME Annual Meeting 2007, Preprint 07-024, <https://library.e.abb.com/public/d234c3b342838f38c12572d400257ddd/SME_07-024_11.pdf> | p. 4 | synchronous motors: "high inrush starting current of 400 to 600 % of nominal current"; soft starter: "only possible if the motor is clutched and started unloaded"; voltage source inverter drives: "very smooth starting behavior and are well suited for weak networks" | 925b818d461ab8face1ac8b3a71f8bbdbd39b5fcb8e3c65701f62930f62f03ed |
| ABB, "Ring-geared mill drives RMD Plus", 2018, <https://library.e.abb.com/public/25ce82cc89a14c85a862dd840abcdff8/Ring_geared_mill_drives_LR_web.pdf> | p. 6 | "Suitable for weak networks, the system has low starting current seen by the network and power factor to the network higher than 0.95 lagging under all conditions" | c536a3aa37eef6ecb65e93495ae958740b489d459749fbdca4d34e0a0ef5514e |
| von Ow, Gerhard (ABB), SME Annual Meeting 2010, Preprint 10-136, <https://library.e.abb.com/public/5b606fbcfd3d9f83c12576e200535242/Paper_SME_2010_Ravani_vonOw10-136.pdf> | p. 2 | "Presently SAG mills are mainly driven with variable speed drives" | 18a3658de616141373abc1f1757618ce56e21d6a67a2d8a12173e1381b41673d |

## PR 2, issue 27, first part: 110/33 kV transformers

Seven units in `gridspine/templates/data/campus_assets.yaml` and a new defaults-pack version that pins the file. The model for it is `test_library_defaults_pack_campus_220_110.py`. Losses as printed (GK, after CLG03-SOURCE-1). PEI = 1 - 2 sqrt(P0 Pk) / Sr, my calculation; tiers from Regulation 548/2014 as amended, Annex I Table I.7, read on legislation.gov.uk.

| MVA | Cost row [EI-NVL], SEK 2022 | No-load / load kW | Impedance % | PEI % | Tier 1 / Tier 2 |
|---|---|---|---|---|---|
| 16 | R-NR-T-5-1, 10635175 | 11 / 100 | 10 | 99.585 | 99.615 / 99.663, misses both |
| 20 | R-NR-T-5-2, 12632363 | 12 / 110 | 10 | 99.637 | 99.639 / 99.684, misses both |
| 25 | R-NR-T-5-3, 13029601 | 14 / 115 | 10 | 99.679 | 99.657 / 99.700, misses Tier 2 |
| 31.5 | between 5-4 (13438444) and 5-5, as TR_132_33_31p5 | 18 / 125 | 12.5 | 99.699 | 99.671 / 99.712, misses Tier 2 |
| 40 | R-NR-T-5-5, 14006581 | 20 / 140 | 12.5 | 99.735 | 99.684 / 99.724, meets both |
| 50 | between 5-5 and 5-6, as TR_132_33_50 | 25 / 160 | 12.5 | to calculate | 99.696 / 99.734 |
| 63 | R-NR-T-5-6, 15920189 | 27 / 190 | 12.5 | to calculate | 99.709 / 99.745 |

- Losses and impedance: IEEMA, "Power Transformer - Standardisation Manual", Chapter 1, Annexure 1.1, PDF p. 11, table "145kV class transformer", low-loss column, <https://ieema.org/wp-content/uploads/2020/07/TManual-Chapter-01.pdf>, sha256 a062b1daf6e80de9117767848e3b779deaedb2d6a9a1e571833230193be6552d, read 22 December 2026. The edition is not noted yet.
- Cost: the xlsx cited in the library as [EI-NVL], sheet "NVL RP4", class 123-145/36-52 kV; the file read today has sha256 c519098d5b63d868e3532c598b4672192ab6179075fd8499023fd5530e7a3637.
- No-load current: 0.1 %, the class rule, no source.
- Cross-checks only: Hitachi Energy's table (110 kV: 31.5 MVA 12.5 %, 18/135 kW; 40 MVA 14 %, 21/175 kW) and the GRID Infrastructure Solutions data sheet 2025, p. 2 (110 kV, low side 6.3 to 11 kV: 20 MVA 10.5 %, 17.7/88 kW). GK did not open these two.

Conditions of GK GridSpine (12):

9. Notes per unit: low-loss column, 145 kV class (not 123 kV), its efficiency index beside Tier 1 and Tier 2, and "misses Tier 2" for 16, 20, 25 and 31.5 MVA, also Tier 1 for 16 and 20. Say that new units placed on the EU market must meet Tier 2.
10. Impedance: 10 % at 16 to 25 MVA is above the 8 % of TR_132_33_25. That is the safe side for grid strength, but not for switchgear duty. The note says so.
11. Add 50 and 63 MVA in the same pack version (in the table above). A reason against it goes into the PR body.
12. `test_campus_assets.py:568` asserts that 110/33 kV has no entry. Move it to a pair that is still missing; do not delete it.
13. A test that the library differs from the last pin only in the new units and the citation. The source gets a key, the document's edition, the date it was read and its sha256.
14. GK A2 (14), session_01G7qCukHXsgV2UEkGxhWdJd, looks at the cost rows and the pack version.

Both PRs: the nine templates before and after. A check that changes from fail or unknown to pass is named in the body with its cause.

Second part, the 110 kV cable for the hybrid plant: only after issue 24 is on master. Not started, no sources looked for.

## Nine templates, before

Master 0f35efbb1c, all nine solved and studied; the concentrator at a gap of 0.5 %, the others at 0.01 %. `before-campus.txt` is the campus study, `before-mill-rows.txt` the motor-start rows, the harmonic row and the two gates (from `mill_rows.py <folder of solved .nc>`). The concentrator before: three mills at 29.6282 %, warn; motor gate fail; restart gate 3 units fail; harmonics unknown. No other template has a motor rating.

The solved networks are not kept. `solve9.py`, `nine_sites.py` and `table.py` are on `claude/one-connection-checks`, `.scratch/integrated-design/nine-sites/`. Three at a time, all nine solve in about 10 minutes, the concentrator in 6 of them. For PR 1 the start method is not read by the solve, so one set of solved files serves both sides once `links.start_method` is set to the template's new value in the "after" copy.

## After (22 Dec 2026)

Pictures of a failed row (a mill set to direct on line): `expert-light.small.png`, `guided-dark.small.png`.

Concentrator mills 1 to 3: 29.6282 % warn, now 1.6164 % pass (assumed data). Motor-start gate: fail, now not evaluated (`motor_start_unknown`). Restart gate: 3 units fail, now not evaluated (`restart_unknown`). Campus studies of all nine templates and the motor rows of the other eight: no change. The limit issue is filed as issue 33.
