<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Plan: a battery counts at the grid connection only with a stated control

Status: plan, waits for GK A2's GO. No code yet.
Issue: 31 on `claude/reliability-network-spec` (owner: BATTERY-RELIEF-1, BATTERY-RELIEF-2). Read on master 05ac647b and on `claude/reliability-engine-fixes-1` @a0e22025.

## 1. The rule in one formula

Per hour and draw, on the site's side of the connection:

- `need` = load above what is left (after today's `split` of cut-off sections).
- `planned` = load above what would be there with nothing out, in the same hour: every unit and connection at its own size in that hour. A unit removed by the capacity credit, and its firm block, are removed or added in both.
- `up` = at least one import connection in service with capacity above 0 in that hour. A connection without failure data (firm block) is up whenever its size is above 0.
- `up` and `need > planned`: the batteries without a working control share `min(need, planned)`; the rest is held.
- Else: today's dispatch, the same bytes.

Consequences:

- Nothing out: `need = planned`, nothing is held.
- No connection up, or off the grid: today's figure.
- A cut-off section keeps its own battery (`_PocketRun`), unchanged. Batteries outside it follow the rule.
- Recharging is the surplus pass, unchanged: it never sees a held draw.
- The planned part uses the battery's charge at that moment, which an earlier outage may have lowered. That can only make the figure worse, never better.
- A unit out for planned maintenance counts as "something out". Low wind or sun does not.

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

**Treatment**, on every payload: `held`, `controlled`, `off_grid`, `no_battery` or `connection_unknown`; per battery its reason; whether anything was held in any draw. `held` and `controlled` are the names in P0's records (`Index.battery`, #3098 @eff145b4); `no_battery` is None there. The records have no value yet for `off_grid` and `connection_unknown`: open between P0's next session and GK A2 (P0's proposal for the second: "held", or not judged with the reason).

**Figure beside:** the same batches and seeds once more, only when it can differ:

- something was held: with every battery helping ("With the battery's help"; with several, some of them controlled: "With the help of all batteries");
- every battery has a complete control and one was needed: all held ("Without the control").

A field of the payload says whether the two differ; no reader compares rounded figures. It costs the time of the simulation once more on those sites. When they are equal, only the details and the report say so.

**Grid drawn as a generator, or a connection that does not separate the site:** `connection_unknown`; the batteries count as today and the result says that the rule could not be applied and how to state the connection. Of the templates that is the hybrid plant (no load).

## 6. Saved results

The energy-hub study is the one study a project keeps on disk. `engine_revision.py` (engine fixes PR) goes from 2 to 3: a study made before reads as corrected since, as there. Spared on proof only: no battery that is credited hourly, or no identified import connection in use. So this PR lands after that one. A saved project has no control stated, so its batteries are held at the connection.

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

## 10. Questions to GK A2, my proposal first

1. **"Up" with a grid area:** (a) the connection is in service and delivers more than 0; (b) in service, even when the grid behind it has nothing to give. Proposal (a): with nothing coming in there is no overload to relieve.
2. **Two transformers:** `n.transformers` are not in the simulation at all today (no outage, no limit), so a site drawn that way has no known connection and reads `connection_unknown`. Test 6 therefore uses transformer Links. Enough, or do you want real transformers read as connections here?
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
- Connection not known, warning colour: "The app can't tell which connection limits this site, so its batteries count in every outage and the real shortfall can be higher. Draw the grid connection as a link from the grid to the site."
- Below the cost curve and loops, only with such a battery: "Batteries without a stated automatic control are not counted while a grid connection is still in use."

**Form,** in the outage-data group: Automatic overload control (Not stated / No automatic control / Starts automatically), then Connections it watches (choice list with the app's names), Starts within (s), Fails to start (% of starts), Source. No default. Empty: "Needed before the battery counts at the grid connection." Refusals open with the label: "Starts within: enter more than 0 and at most 60 s." Help: "Choose “Starts automatically” only if the site has, or will have, a control that starts the battery by itself within seconds when a connection is overloaded. The design then relies on it."

**Other readers**

- Old study: the existing headline, then "A battery now counts at the grid connection only with a stated automatic control."
- Reserve margin until the second PR: "The reserve margin still counts the batteries in full, also without a stated control."
- Sweep and stress scenarios: "Here the batteries help in every outage, also without a stated control."

**Pictures in the PR:** second line with its reason in Guided (also dark) and Expert; controlled; one incomplete; connection not known; the form with each choice; the sentence below the cost curve; an old study.
