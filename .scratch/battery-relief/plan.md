<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Plan: a battery counts at the grid connection only with a stated control

Status: GO for the code (GK A2 (14), 22 December, @b19d9de3) with B1 to B13 and section 13. UX GO (sections 11 and 13). GK app's answer on the fields is open.
Issue: 31 on `claude/reliability-network-spec` (owner: BATTERY-RELIEF-1, BATTERY-RELIEF-2). Read on master 05ac647b and on `claude/reliability-engine-fixes-1` @a0e22025.

## 1. The rule in one formula

Per hour and draw, on the site's side of the connection:

- `need` = load above what is left (after today's `split` of cut-off sections).
- `planned` = load above what would be there with no failure in the same hour: every unit and connection at its own size in that hour, a unit in planned maintenance out (B1). With a section cut off, the smaller of two: nothing failed at all; nothing failed but the same sections cut off, their load and their full-size units gone (B1). A unit removed by the capacity credit, and its firm block, are removed or added in both.
- `up` = at least one import connection in service with capacity above 0 in that hour. A connection without failure data (firm block) is up whenever its size is above 0.
- `up` and `need - planned > SHORTFALL_TOL` (B2): first pass, all batteries on `planned` in today's order; second pass, only those with a working control, with the power they have left, on the rest (B3). What remains is held.
- Else: today's dispatch, the same bytes.

Consequences:

- Nothing out: `need = planned`, nothing is held.
- No connection up, or off the grid: today's figure.
- A cut-off section keeps its own battery (`_PocketRun`), unchanged. Batteries outside it follow the rule.
- Recharging is the surplus pass, unchanged: it never sees a held draw.
- The planned part uses the battery's charge at that moment, which an earlier outage may have lowered. That can only make the figure worse, never better.
- Planned maintenance is known ahead, like low wind or sun: it is in the reference, so the battery's use for it counts (B1).

## 2. One place

A new pure function in `mc.py`, `battery_share(need, planned, up, control_ok)`, says how much each battery may serve. It is called before the dispatch in all four paths:

| Path | Where |
|---|---|
| one area, hourly | `mc._simulate_blocks` to `_dispatch` |
| one area, other step lengths | `_follow_step` / `_fullest_first` (engine fixes PR) |
| with cut-off sections | `_PocketRun.dispatch` and `.flow` |
| grid area behind the connection | `mc_zonal.simulate_zonal_blocks`, both step paths |

New on `MCInputs`, set once in `link_supply.assemble_fleet` (behind the loops, the study and `freeze_fixed_plan`): positions of the import units, the firm import per hour, whether a connection was identified. New on `StorageSpec`: its stated control. "Nothing out" is summed in the sampler's own order, so rounding never holds anything.

## 3. Prototype, not the app's chain

Master's own `_dispatch` and samplers, load 80 MW, battery 20 MW and 100 h, 1 % and 6 h, 400 draws, h/yr (95 % ranges about 0.2 to 4):

| Case | Today | Held | Control never fails | Control fails 10 % | No battery |
|---|---|---|---|---|---|
| Two connections of 60 | 0.88 | 175.66 | 0.88 | 18.52 | 175.66 |
| One of 60 that never fails, genset of 20 | 7.81 | 89.68 | 7.81 | 13.98 | 89.68 |
| One of 60 and a genset of 20, both can fail | 124.72 | 175.66 | 124.72 | 127.73 | 175.66 |
| Two of 60, load 130 for 4 h a day (planned shaving) | 30.13 | 175.66 | 30.13 | 44.76 | 1606.27 |
| Off the grid, two gensets of 60 | 0.88 | 0.88 | 0.88 | 0.88 | 175.66 |

The first two rows differ from the issue's 0.76 / 175.37 and 6.84 / 86.12 within the ranges (other seed and horizon).

## 4. The stated control

Columns on `StorageUnit` and on a split storage's `Store`, created only when used:

| Field | Values | Empty |
|---|---|---|
| `relief_control` | "", `none` or `automatic` | not stated: held. `none` is held too, but says the user has answered (UX (67)) |
| `relief_protects` | names of the connections it watches | incomplete: held, named |
| `relief_response_s` | above 0, at most 60 | incomplete: held, named |
| `relief_failure_on_demand` | 0 to 1 | incomplete: held, named; never assumed |
| `relief_source` | text | counted, the result says "no source given" |

- Failure is drawn once per demand: when an overload starts, for that battery, and it holds until the overload ends. Own random stream per battery (keyed by its name, as the sections' feeders), so no other draw moves. It comes on top of the battery's own unavailability.
- It counts in an hour only when every connection that is up is on its list.
- Several batteries: those with a working control serve the held rest, after the planned part.
- The response time is compared with what the branch or relay allows only in issue 07. Until then the result says "not compared with the connection's own limit".
- Home: the network. The campus draft copies the fields to the battery's row; issue 07 reads them there. Issue 07's (e), a control listed as a requirement of the design, starts here as a line in the result.

## 5. Every reader

| Reader | Change |
|---|---|
| `/mc` study, energy-hub certificate (one area, grid area, sections) | rule, treatment, figure beside |
| Cost curve points, coupling and margin loops, ELCC, portfolio credit | rule and treatment; no second figure, since it never enters a curve or target |
| `snapshot_hash`, `baseline_key` | the new inputs join the hash, only when present |
| Report, workbook, compare, provenance, review, readiness row, verdict line, assistant's results | carry the treatment with the figure, the way the engine fixes PR carries `clock` |
| COPT screening | has no storage: unchanged |
| Island survival, backup sizing | grid out: unchanged |
| N-1 sweep, stress scenarios, contingency dispatch, energy-cap search | re-solve the network, where a battery helps with foresight. Not this step. Question 5 |
| Reserve margin | second PR, section 8 |

**Treatment**, on every payload: one line per battery with P0's fixed names (#3098 @0bd2bdb0, `BATTERY_USES`, `BATTERY_CODES`): `held` (`no_control_stated`, `no_control`, `control_incomplete`, `connection_not_watched`), `controlled`, `off_grid`, `connection_unknown`, `not_counted` (`ups`), with the words; per figure `battery_matters`. No battery: an empty list. The figure beside carries P0's ids `battery_help` or `without_control`.

**Figure beside:** the same batches and seeds once more, only when it can differ:

- something was held: with every battery helping ("With the battery's help"; with several, some of them controlled: "With the help of all batteries");
- every battery has a complete control and one was needed: all held ("Without the control").

A field of the payload says whether the two differ; no reader compares rounded figures. It costs the time of the simulation once more on those sites. When they are equal, only the details and the report say so.

**Connection not known:** the batteries are held, see B5. Of the templates that is the hybrid plant, which has no load and is not run.

## 6. Saved results

The energy-hub study is the one study a project keeps on disk. `engine_revision.py` (engine fixes PR) goes to 7 (its place among the PRs that change the engine): a study made before reads as corrected since, as there. Spared on proof only: no battery that is credited hourly, or no identified import connection in use. So this PR lands after that one. A saved project has no control stated, so its batteries are held at the connection.

## 7. Tests first, each with a mutant

1. The table of section 3 against exact hand figures for the flat cases, one mutant with the grid always up.
2. Held equals "no battery" where nothing is planned; the planned part survives; planned power above the battery's own.
3. Control 0 % gives today's bytes, 100 % gives held, 10 % between; the draw of a second battery does not move the first.
4. Connection out, off the grid, cut-off section, no battery: byte-identical.
5. All four paths agree; a grid area without limits equals the one-area run.
6. One connection drawn as two import Links, and as two transformer Links at the connection point (`eh_poc`, either direction): one result.
7. Sampled and firm connection, connection at 0 by schedule, per period.
8. Hashes differ when the control or the connection differs; ELCC replays its baseline.
9. Fields: create, edit, empty, duplicate, import; a network without them gets no column.

## 8. Reserve margin

Counted: none of the nine templates sets a reserve margin, so no shipped size moves. It becomes the second PR right after. Until then a result with a margin and a battery behind a connection says that the margin still counts the battery in full.

## 9. Size and order

About 1,500 lines with tests. After the engine fixes PR, before P0's PR 2. If it grows past that: engine, record and API first, then form and texts, both before the merge of either.

Agreed with reliability engine fixes (5) on 22 December: its PR 1 merges first and this one is built on its head; `_fullest_first`, `_next_change` and `_follow_step` are final unless a review asks. Its PR 2 needs a revision number in `engine_revision.py` too: whoever lands second takes the next free one and keeps the other's proof. Its PR 3 may count shortfall events beside the dispatch.

Not changed, named: other gensets pick up at once when one fails.

## 10. Questions to GK A2, my proposal first (answers in section 12)

1. **"Up" with a grid area:** (a) the connection is in service and delivers more than 0; (b) in service, even when the grid behind it has nothing to give. Proposal (a): with nothing coming in there is no overload to relieve.
2. **Two transformers:** `n.transformers` are not in the simulation at all today (no outage, no limit), so a site drawn that way has no known connection and reads `connection_unknown` (held, B5). Test 6 therefore uses transformer Links. Enough, or do you want real transformers read as connections here?
3. **`physical_connection`** (rule 5) is not on master. (a) Read the column when it is there: import Links with the same text and the same failure data become one unit, different data is refused by name. (b) Leave it to issue 16. Proposal (a).
4. **Limit of 60 s** for "within seconds": my number, no source. Fine as an input limit?
5. **Re-solving studies** (N-1 sweep, stress): name the difference in their result here, own issue for the change. Agreed?
6. **Failure once per overload**, not once until repair. Agreed?

## 11. Page and texts: UX (67) GO with changes, 22 December

Shown names in curly quotes, five and then "and N more", with a plural form.

**Result**

- Second line only when the figures differ, muted: "With the battery's help" / "With the batteries' help". Visible reason below: "Not counted: no automatic control is stated for “bess_1”. State a control ›" (scrolls to the fields and focuses them, in place in Guided, with Back). For `none`: "Not counted: “bess_1” has no automatic control.", without the link.
- At (i): "When a unit or a connection is out and a grid connection is still in use, a battery counts only if an automatic control starts it within seconds. It always counts for planned use, such as peak shaving, and when no grid connection is left."
- Controlled: "“bess_1” counts at the grid connection through its automatic control, which fails in 1 % of its starts." Several batteries: one line each.
- Incomplete, one sentence per field: "“bess_1” is not counted at the grid connection: the chance that its control fails is not entered." / "the connections its control watches are not entered." / "the start time of its control is not entered." / "its control does not watch “grid_import_2”."
- No source: "No source is given for the control of “bess_1”." Start time, muted: "The start time is not compared with how long the connection can carry an overload."
- Connection not known, warning colour: the first text is withdrawn, since the batteries are now held (B5). Proposed, waits for UX (68): "The app can't tell which connection limits this site, so the result does not count its batteries when something is out. The range covers both cases. Draw the grid connection as a link from the grid to the site." Off the grid without any sign of a grid: "No grid connection found: treated as off the grid."
- Below the cost curve and loops, only with such a battery: "Batteries without a stated automatic control are not counted while a grid connection is still in use."

**Form,** in the outage-data group: Automatic overload control (Not stated / No automatic control / Starts automatically), then Connections it watches (choice list with the app's names), Starts within (s), Fails to start (% of starts), Source. No default. Empty: "Needed before the battery counts at the grid connection." Refusals open with the label: "Starts within: enter more than 0 and at most 60 s." Help: "Choose “Starts automatically” only if the site has, or will have, a control that starts the battery by itself within seconds when a connection is overloaded. The design then relies on it."

**Other readers**

- Old study: the existing headline, then "A battery now counts at the grid connection only with a stated automatic control."
- Reserve margin until the second PR: "The reserve margin still counts the batteries in full, also without a stated control."
- Sweep and stress scenarios: "Here the batteries help in every outage, also without a stated control."

**Pictures in the PR:** second line with its reason in Guided (also dark) and Expert; controlled; one incomplete; connection not known; the form with each choice; the sentence below the cost curve; an old study.

## 12. Conditions of GK A2 (13), 22 December, and how each is met

They hold over the text above.

**Answers:** 1 (a), and "up" also when the grid area's own surplus is 0 but its stores can still send through the Link; a Link taken down by its common-mode event is not up. 2 Transformer Links are enough for test 6; own issue for real transformers. 3 (a), sizes added per period, different data refused by name, other units' streams move only where the column is used, with a test. 4 60 s is the app's limit, not a standard; code and help say so. 5 Own issue in the same push; P0 takes no figure from those studies. 6 Once per overload.

| | Condition | Here |
|---|---|---|
| B1 | Planned maintenance is in the reference. With a section cut off the reference is the smaller of two: nothing out at all; nothing out with the same sections cut off | The sampler returns the no-failure size per hour, `planned_out` applied, and per section its part. `planned = min(whole, whole without the cut sections)`, not below 0. The text at (i) names planned maintenance |
| B2 | Held only when need minus planned is above `SHORTFALL_TOL`; same order of summing | Both |
| B3 | Two passes: all batteries on the planned part, in today's order; then only those with a working control, with the power left, on the rest. In `_follow_step` too, at least 100 random mixed cases against short parts | One function for both step paths. A battery without a control never gives more than with nothing out |
| B4 | Only batteries on the site's side are held; grid-side stores work as today. Reference of the connection: min(Link size in that hour, delivery times the area's surplus with nothing out there). The result says that a shortage inside the grid area is treated like a full connection | `mc_zonal`: `offer`, `support`, `charge` unchanged; the area gives its no-failure offer |
| B5 | Connection not known: batteries held as if a connection were up in every hour. The range spans both figures, so the goal reads reached or missed only when both agree, else not decided with the reason. Curves and loops use the held figure | The second run always happens there; `lole_ci` and `eue_ci` take the lower of the lower ends and the higher of the higher ends. Signals below |
| B6 | One uniform number per step, draw and battery from its own stream, whether or not an overload happens. An overload is a run of steps with need above planned and a connection up; a second outage inside it is not a new demand. A period starts new. Two controlled batteries fail independently, and the result says so when there are two or more | Stream keyed by the battery's name. The number at the first step of the overload decides |
| B7 | A name of one `physical_connection` covers the whole connection. A name that is no import connection is refused at the form and reads incomplete in an old file | `control_incomplete`, with the name in the words |
| B8 | Exact tests: 174.3, 87.6 and 0.876 h/yr with batteries that never run empty; the planned case with 4 of 24 h above the battery. Mutants also for B1 (both halves), B3 (order of the passes), B4 (grid store held), B5, B6 (new draw at the second outage) | Added to section 7 |
| B9 | Convergence, draws and verdict from the held figure; the figure beside uses exactly its batches. No check that help makes the figure better | The batch sizes and seeds of the first run are replayed |
| B10 | Before and after table of all nine templates through the app's chain: certificate, cost curve, ELCC, and both loops where the loop picks a size, solved sizes. Hybrid plant: "not run, no load". To the coordinator for the owner before the merge | With ranges, plus the added-battery cases and the site with its connection at the limit |
| B11 | Time and memory of both runs on the staged data centre | Measured before and after |
| B12 | Names of P0's records | Section 5 |
| B13 | Before the PR: every place that stores a figure of this simulation, and what marks each as old | List in this folder. Known so far: the energy-hub study and its report, comparison rows (`routers/compare.py`), report files and their evidence, the provenance graph, the workbook export |

**`connection_unknown`** (B5), any of these where no usable import Link separates the two sides:

- an import Link that does not separate them, or was matched by its carrier only;
- an `eh_poc` bus or a grid role without a usable Link;
- a real transformer at the connection point;
- a generator with a grid carrier or a grid role on the site's side;
- an import Link left out of the count for missing outage data (mine: its size is not in the supply, but the connection is there).

**`off_grid`:** none of these, or every import Link has size 0 in every hour (the microgrid's open tie). The first says "No grid connection found: treated as off the grid."

**Issues in the same push as the code:** real transformers as connections; the N-1 sweep and stress scenarios.

**Reviews:** GK A2, GK GridSpine for the control's record, GK app for field and API (plan first), UX, second pass.

## 13. Final answers, 22 December (they win over the text above)

**GK A2 (14)**

- An import Link left out for missing outage data: `connection_unknown`, also when other import Links are usable. The text names the Link and says to enter its outage data.
- A Link with size 0 in some hours only is a connection and is not up in those hours.
- No test may claim that more help or more capacity gives a better figure with two or more batteries: the fullest serves first. The range takes the lower and the higher end of the two runs, whichever run they come from.
- The owner's table says plainly that B1 and B5 go beyond what the owner decided.

**UX (68)**

1. Connection not known, warning colour: "The app can't tell which connection limits this site, so it does not count “bess_1” after a failure. The range goes from the result with the battery's help to the result without it." Several: "... does not count the batteries after a failure. ... with the batteries' help ...". Only when not decided for this reason: "The goal is met by only one of the two, so it is not decided." Last sentence by the cause, which is a field:
   - no grid link drawn: "Draw the grid connection as a link from the grid to the site."
   - without outage data: "Enter the outage data of “grid_import”: it has none." / "... of “grid_import” and “grid_import_2”: they have none." (five names, then "and N more"; Guided: the app's plain name and a link to the outage-data group)
   - any other cause: words to be asked for (a link that does not separate the sides, or was matched by its carrier).
   "With the battery's help" may stand beside it; no "Not counted: ..." line then, also when a control is stated.
2. Off the grid, muted, only with a battery: "No grid connection found: treated as off the grid, so “bess_1” counts in full." / "... so the batteries count in full." Then "If the site has a grid connection, add it." (Guided: "add it" links to the Connection & grid step).
3. At (i): "When a unit or a connection has failed and a grid connection is still in use, a battery counts only if an automatic control starts it within seconds. It always counts for planned use, such as peak shaving or planned maintenance, and when no grid connection is left."
4. Pictures: connection not known, decided or with the outage-data cause; the same not decided (one of them dark); the off-grid line; the rest of section 11.

## 14. Which battery covers the planned use (E4-60, GK A2 (14), engine revision 16; wins over B3 above)

- **Order:** batteries without a control first, then by the control's failure on demand, the highest first. Equal ones share by power; when one is empty the others take its share. A control that watches another connection counts as not started; its place in the order still follows its own failure on demand.
- **Where it holds:** sites with batteries of both kinds, in every step, also with no connection up (there any battery serves the rest). Sites whose batteries all have a control: only in the steps of an overload in which one of them has not started.
- **Where it does not:** one battery, no control at all, connection not known, the figure without the controls. The fullest goes first there, bit for bit as before.
- **The failure's part** goes to the free batteries by level, as in B3.
- **Not decided:** where, with nothing out, this order leaves more planned use uncovered than the order by level. Checked once per study.
- A size of 1e-6 MW or less is no battery.
