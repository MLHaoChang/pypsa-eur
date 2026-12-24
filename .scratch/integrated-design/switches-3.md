<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Slice 3: a campus with switches can be saved and studied

Status: ready-for-agent (GO of GK GridSpine (12) and of UX (68), 22 December, on 8a6fe9bd, with the conditions at the end; where they differ from the text, they win)
Parent: `switches.md` (S1 to S10), `switches-handoff.md`. On top of #3114.

After this slice a user can save a campus file with switches and run it: critical hours, sizing, grid-code table and fault levels are calculated. Every study that does not know switches yet gives its reason in its own place, as today when one cannot run.

## 1. What opens, by name of the study

`_run_campus_spec` and `load_run_campus` take the reader's name, and `SWITCH_READERS` gets these and no whole driver module:

| Reader | Opens |
|---|---|
| `gridspine.ranking.campus` | the critical hours |
| `campus_study.check_campus`, `.prepare_campus` | the save, and the start of a run |
| `campus_study.rank_campus`, `.size_campus`, `.rate_campus` | the run up to the ratings |

Closed, each with its reason in its place on the page: harmonics, voltage stability and control, dips and restart, sub-synchronous screens, planning, grid strength, the PSS/E and PowerFactory files, equipment schedule, purchases.

- **Refused at the save:** switches together with island data (a unit's `island` block or `island.requirements`). The island checks stop the whole run today. They open with the island slice.
- **Purchases** are on by default and would stop the run after sizing. Proposal: the run ends normally and the purchases read "Not calculated", with the reason. The joint optimisation is refused before it starts.
- The gate's text says "Take the switches out of the campus file and save it". For a study that is closed after a save, that is wrong advice. New text for those: see 6.

## 2. Critical hours (`ranking/campus.py`)

- Buses joined by a closed contact count as one; an open contact is no way. Transformers between the same two joined groups form one group, so two transformers on a closed coupler are one criterion `A+B`.
- A bus without supply in the normal position: its units count in `consumption_mw` and `renewable_mw`, because the ranking picks hours and a cut hour must be picked, not hidden. A transformer group with nothing behind it gets no column.
- Pure Python from the file, through `schema.switches.contacts`; no pandapower in the ranking.

## 3. Sizing (`size_campus`)

- Hands `Supply(cases, at_connection_point(campus))` to the compliance table.
- Per hour and case: `no_supply` stands in `campus_lf_pcc.csv` beside `converged`; `campus_lf_switch.csv` holds the current, the rated current and the state of each switch. Both only with switches.
- Fields for the page, from the engine and never from a text: number of cases, cases without a result, units, buses and open switches concerned, and per switch the number of cases in each state.
- `rate_campus`: no cable or switchgear is chosen for a bus or a cable that has no supply in any hour; the row says so.

## 4. Fault levels in every position

- `position_fault_levels(campus, installed)`: all positions the interlocks allow, plus those they allow only while one transformer or cable is out. **Reason for the second part:** with a main-tie-main scheme the interlock forbids the closed coupler in normal operation. With one transformer out it is closed, and the fault current is then one transformer plus the machines of both sides, which can be above the normal position.
- One calculation takes about 16 ms on a small net. Up to 32 positions per period are calculated in full, so S6 leaves nothing "not judged". Above 32: the normal position and those with one operation; the rest is named as not judged and `switchgear` then reads "unknown" at best.
- `switchgear` takes the worst position. The detail names the position when it is not the normal one.
- A bus without supply reads "no supply", without a figure.
- **Fault current through a closed switch**, against `ik_rated_ka`: the fault on each side in turn; the switch carries what the other side feeds. Taken from pandapower on a copy where that contact has an impedance of 1e-5 ohm. Tried on two transformers with a converter and a machine on one side: 11.19 kA and 8.91 kA of 20.10 kA, equal to the same net with a short line. For a transfer switch the same on its closed contact. No rating: not judged, by name. New compliance row `switch_fault_level`, only with switches.
- Test against a sum by hand, since pandapower calls its branch results beta. If a case differs from the hand sum, the row falls back to the full fault current of the bus, which is never too low, and says so.
- The making (peak) current of a switch is not checked; the notes say it (S6).

## 5. Owed from the reviews

- Test: mill, position A, coupler closed, `i_rated_ka` 0.24, TB with `vk_percent` 8.0: fails, worst case `N-1:TA`.
- UX's words for the switch row (issuecomment-7957258016), with "in 1 of 8 cases".
- `cable_loading` in the purchases table (as-is status copied; a pass with no result; NaN skipped): written up as an issue and fixed before purchases open to switches, not here.

## 6. The page (`CampusElectricalPanel.tsx`, Guided and Expert)

- Grid-code table: rows `switch_loading` ("0.217 kA of 1.25 kA") and `switch_fault_level`. A row beside a cut hour has a short sentence; the whole reason stands once below the table.
- Transformers: "Not judged" where the sizing table says so.
- Short circuit: the worst position per bus; its name under the figure when it is not the normal one. "No supply" instead of a dash.
- A closed study: "Not calculated: this study does not know switches yet."
- No field to enter switches: that is slice 7. Until then they are entered in the file.
- Pictures: the table with one cut hour, an overloaded switch beside one not judged, the sizing table; Guided and Expert, one dark.

## 7. Size and order

One PR, at most about 1,500 lines. If it gets larger, it is cut in two and the save opens in the second: first 2 to 5 with every entry still closed, then 1 and 6. Relays, sequence networks, harmonics and island follow as slice 3b.

## Tests

- One open and one closed switch per opened reader; a transfer switch on each source; a campus without a data centre.
- Main-tie-main where only the position with a transformer out is above the rating: `switchgear` fails and names it.
- 32 and 33 positions.
- A run from save to results on the backend with a cut hour: never a pass, the run ends normally, each closed study has its reason.
- Save refused: switches with island data.
- Without switches: all nine templates, every file of the run byte for byte as before (S10).
- Mutation run on each changed engine module.

## Cut in two

- **PR A, engine:** ranking, sizing, fault levels, compliance rows. The save, the start of a run and the page stay closed: no user reaches it.
- **PR B, the save:** the page, the closed studies, purchases, old results, every way in.

## Conditions of GK GridSpine (12)

1. A position with an element out fails the row: the interlocks allow it. (a) That element is really out of service in the calculation. (b) The limit follows from the measured time, about 10 s per period; a position other than the normal one needs only the max case. Above the limit: the normal position and those with one operation, each also with one element out. (c) A refusal of `allowed_positions` becomes "not judged" with the reason and does not stop the run. (d) Order: fail, unknown, not rated, pass.
2. Every position is judged on Ik'' and on the peak; the one with the highest utilisation of either is named, with the element that is out. `ikss_min_ka` says which position it belongs to. `campus_short_circuit.csv` keeps one row per bus and period with the worst figures (read by `rate_campus`, `campus_ratings`, `campus_invest`, `campus_milp`); the figures per position get their own table.
3. Fault current of a switch: (a) first the full Ik'' and peak of the bus; both within the rating is a pass. (b) Only above that its own share, and only without another closed way beside it: there pandapower gives 0.0 kA. (c) Checked at run time: the shares of the two sides add up to the full Ik'' within 1 %, else, or with a NaN, 0 or missing figure, the full figure counts. (d) The share is judged on its peak too. The making current stays in the notes. (e) Tests: hand sum; second coupler; way over a third board; a side with only converters; switches in series.
4. Ranking: from topology and the hourly table, for all hours, the power on buses without supply (`P_TOL_MW`, and the cases with a transformer out). Each period with such an hour gets the one with the most power cut off, with its own reason. Text: "of the studied hours". Test: a dead board with a load only in one hour of low consumption fails.
5. `solve_cases` takes a transformer out only in groups of two or more, so nothing checks one transformer that carries both boards after a coupler closes. The table says for each such group: "Not judged: loading and voltage after switching over".
6. A bus without supply in every position has no figure, and `switchgear` does not pass if it has a rating. With a machine or converter on it: its own fault current is not calculated. Without supply in some positions only: the others count.
7. (B) A closed study shows no result from before the switches were added: outdated or not calculated, also in reports, chat, readiness and exports. Test with harmonics results and a switch added later.
8. (B) "Not calculated" is never a pass: every reader that sums studies up (readiness, assurance, reports, chat, comparison) is listed, with one test.
9. (B) Every way in uses the same gate: save, chat edit card, import, copy or restore of a project, API routes.
10. `campus_lf_switch.csv` is always written when the campus has switches, also without rows; a missing file says why, never "no switches".
11. Byte-for-byte equality of all files for the nine templates.

## Answers of UX (68), for PR B

- Purchases: the run ends normally; no 0 and no total without them anywhere; investment case with the amber flag "The purchases are not calculated, so the case does not include their cost."
- Closed studies: "Not calculated: this study does not support switches yet." Once at the top of the results: "This campus has switches. Not calculated yet: harmonics, ..., purchases.", from the source of the gate. The headline does not read complete or compliant.
- Save refused: "Not saved: switches together with island data are not supported yet, because the island checks would read every switch as missing. Take either the switches or the island data out of the file, then save again."
- Short circuit: "Highest with “BC” closed", "Highest with “BC” closed and “TR1” out", "Highest with “TS-PUMPS” in position B" with the file's name of the position; normal position: nothing; "No supply". Beyond the limit: "4 of 36 switch positions are not calculated, so this is not judged."
- Rows "Current through switches" and "Fault current through switches". Details "“BC”: 11.19 kA of 20.10 kA."; "“BC”: the full fault current of the bus is used, because its own share is not known."; "The peak current when a switch closes onto a fault is not checked."
- "After the run" shows the new rows with the same names and states.
- At the campus file, Expert: "Switches can be entered in the file only; there are no fields for them yet."
- Pictures as in section 6, and: short circuit with a named position and a "No supply" bus; the line at the top with one closed place; purchases "Not calculated" with the amber flag; the save refused. The second or third in dark.
