<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Switches in the campus electrical model: plan

Status: ready-for-agent (GO of GK GridSpine (6) for all slices, 22 December, on 37406cd4, with conditions S1 to S10 at the end; they replace W1 to W9, and where they differ from the text, they win)
Owner rules: SWITCHING-1, -2 and **-3** (22 December). Conditions 16 to 26 and N15 to N17 are final in `03-switching.md` @1365fa52 on `claude/reliability-network-spec`.
Review: GK GridSpine (7), GK A2 (8), UX (64) (editor), Security (file fields)
Read with: `../reliability-network/issues/03-switching.md` (agreed conditions 16 to 26, N15 to N17) and `packages.md`, on `claude/reliability-network-spec` @223eb022.

This package adds the data, their entry, and the load flow and fault level in either position. It produces no reliability figure.

## What I checked first (master 05ac647b)

| Finding | Consequence |
|---|---|
| pandapower 3.1.2 fuses the two buses of a closed coupler, in load flow and in fault level. Two 40 MVA transformers with 30 and 10 MW: loading 76 % and 25 % open, 50 % and 50 % closed. Fault level at the 20 kV buses: 9.65 kA open, 17.37 kA closed. | The net element is `net.switch` with `et="b"`, as a series capacitor's bypass is today. |
| pandapower gives no current for a closed coupler (NaN). | Its loading needs our own current balance. |
| A bus with no supply gets voltage NaN. `campus_compliance._voltage` turns a first NaN into "pass", and a later one is skipped. The load on that bus silently becomes 0 MW. | Dead buses are found before any check, by name. |
| Several readers build their own network from cables and transformers and never look at switches. | Each is fused or refuses, see the reader table. |
| A campus file with an unknown key is refused. | Until the readers are ready, a file with `switches` stays refused, so no half-finished state can reach a user. |
| I found no one-line diagram of the campus in the frontend. | The diagram is new work, not an extension: question 1. |

## The data

```yaml
campus:
  switches:
    BC-20:
      kind: bus_coupler            # bus_coupler | tie | transfer_switch
      from_bus: MV-A
      to_bus: MV-B
      normal_position: open        # required
      control: remote              # optional; left out = remote, listed as assumed
      switching_time_s:   {value: 0.1,     source: assumed}   # remote only: from the fault until supply is back
      failure_rate_per_year: {value: 0.0036, source: assumed} # all its failures
      repair_time_h:      {value: 83,      source: assumed}
      test_interval_years: {value: 2,      source: datasheet} # time between two tests
      monitored_share:    {value: 0,       source: assumed}   # failures noticed at once, 0 to 1
      sync_check: false            # optional; may it close onto a live island?
      control_group: SCHEME-1      # optional; switches one controller operates
      i_rated_ka:         {value: 2.0,     source: datasheet}
      ik_rated_ka:        {value: 25,      source: datasheet}
    TS-1:
      kind: transfer_switch
      load_bus: LV-1
      source_buses: [LV-A, LV-B]
      normal_position: LV-A        # one of the two sources, or open
      control: manual
      manual_minutes:     {value: 30, source: assumed}        # manual only
  interlocks:
    MAIN-TIE:
      members: [T1, T2, BC-20]     # switches, transformers or cables
      max_closed: 2
```

- **Interlocks name transformers and cables too.** The usual rule is "two incomers and the coupler, never all three closed". A list of switches alone cannot say it. Allowed parallel operation is the absence of an interlock.
- **A transfer switch is one element with two contacts** that are never closed together. In the net it is two bus-bus switches, `TS-1~1` and `TS-1~2`. Those names can be 14 characters long: no export may cut them so that the two become equal.
- **Three optional fields on units, not in the `switches` block** (SWITCHING-3): per load `ride_through_s`, the longest interruption it survives, and `restart_time_h`, the name process units already use; per battery `takes_over_without_gap`, true or false. The numbers carry a source. Left out, each stays missing: every interruption counts, restart is not counted, the battery does not bridge, and each is listed.
- `ik_rated_ka` has the name the buses already use.
- **Test interval and switching time are two things** and never share a name: how often the switch is tested, and how long it takes to act.
- **A missing test interval stays missing** in the file and in `campus.switches`. It is never stored as 0.
- `failure_on_demand` (0 to 1) is optional and stands for the whole changeover: detection, control and every operation. Order: the entered chance, else the formula with the test interval, else 0.01, assumed. Interval and own chance both entered: refused by name. An entered chance never replaces the share of time under repair.
- `sync_check` (condition 19) and `control_group` (N17, shared control) only store what those conditions ask of the data. Left out: no sync check, no shared control known; both are listed.
- A missing optional value takes the library value and is listed as assumed. **A missing rating has no library value:** it is stored as missing and its check reads "not evaluated".

### Library values, all `assumed` and changeable

| Field | Value | Source |
|---|---|---|
| `switching_time_s`, remote | 0.1 s | ABB, 30 ms High Speed Transfer System, product description, p. 5: under 100 ms in total with conventional breakers and automatic transfer. The same document gives 30 ms for its fast system. |
| `failure_rate_per_year`, `repair_time_h` | 0.0036 per year, 83 h | IEEE Std 493-1980 Table 24, the row `BOP_LIBRARY["mv_switchgear"]` holds. A test keeps the two equal. |
| `manual_minutes`, offered by the editor | 60 min | engineering judgement: I could not open a public source |
| `ride_through_s` of a load | none stored; the editor offers 0.02 s for computer load | ITI (CBEMA) curve application note, section 3.6: an interruption "may last up to 20 milliseconds". It covers IT equipment on 120 V, 60 Hz systems; the label says so. Read in a reproduction on powerquality.blog, not at the publisher. The file does not say which load is computer load, so the value is never filled in unasked. |

| `monitored_share` | 0 | condition 16 |
| `test_interval_years` | none | I have no sourced default. Condition 24 then uses a chance of 0.01 per demand, `bop.PROTECTION_FAIL_TO_TRIP_PROB`. |

**What the 0.01 can be compared with (S2).** INL/EXT-21-65055 (2020 update), Table 1, report pages 10 and 11, US nuclear plants, chance that **one breaker** does not open or close in **one operation**, column "Mean" of the fitted distribution: 0.000857 at 480 V (`CRB-FTOC-480`, p. 11), 0.00264 at 4.16 and 6.9 kV (`CRBMV-FTOC`, p. 11), 0.00190 at 13.8 and 16 kV (`CRBHV-FTOC`, p. 11); automatic transfer switch 0.00133 (`ABT-FF`, p. 10). A changeover also needs detection and control and usually two operations, which these figures leave out, so they do not show how safe 0.01 is. The editor may show them as "one breaker, one operation", never as a default.

**Calculated in one place.** `failure_on_demand(row)` in `gridspine/schema/switches.py` follows condition 24 exactly and returns the chance, the way it was reached (entered, from the interval, assumed 0.01, or 0 because no failure stays unnoticed) and, for the 0.01, the test interval it stands for. `out_of_service(row)` gives the share of time under repair. The editor calculates nothing. How several switches combine stays with P3b and P4.

### Refused, each naming the switch and the field

Unknown field or kind; missing bus; both ends on one bus; two ends at different nominal voltages (open or closed); `normal_position` missing or unknown; a number that is negative, not finite or not tagged; a chance or share above 1; a test interval of 0; manual with no `manual_minutes` or 0; minutes on a remote switch or seconds on a manual one; an interlock with an unknown or repeated member, fewer than two members or `max_closed` outside 1 to members minus 1; a normal position that breaks an interlock; a name already used by another element. A bus that no position can connect to the grid connection point stays refused as today.

Also refused, from the security review:

- Counts, checked before any loop over names: more than 64 switches, 32 interlocks, or 32 members in one interlock.
- A transfer switch whose `source_buses` are not two different buses, or include the load bus; a source bus named `open`.
- `kind`, `control`, `normal_position` or a member that is not text (YAML reads an unquoted `on` or `no` as true or false); `max_closed` that is not a whole number, `true` and `2.0` included; an interlock name that fails the name check or is taken.
- A number above the upper bound of its field, or other than 0 and below 1e-9, so that rate x repair and rate x interval stay finite: switching time 3,600 s, manual 10,080 minutes, 100 failures per year, repair 87,600 h, test interval 100 years, ratings 1,000 kA. Zero is allowed only for the failure rate, the monitored share and the chance on demand; a time, repair time or rating of 0 is refused. Ride-through and restart get theirs with the fields.
- `sync_check` or `takes_over_without_gap` that is not true or false; a `control_group` that is not text or fails the name check.
- A refusal names the field and shows a shortened value, never the whole input.

A file without `manual_minutes` for a manual switch is refused; the editor fills in the 60 minutes, labelled, when the user picks manual. That satisfies both the owner (a labelled default) and the gatekeeper (never a silent 0).

### Rules stored with the data (`gridspine/schema/switches.py`; the glossary entries come with slice 2, when a file can carry a switch)

- **Every switch that operates, remote or manual, interrupts the load that is dead or cut** for its switching time: from the fault until supply is back, a person's decision included. The time counts in hours and energy, and as one event in the outage frequency.
- **Not counted:** an interruption no longer than the load's `ride_through_s`, and load that a UPS, or a battery that takes over without a gap, carries for the whole time.
- **Restart is not included** unless entered, and the result says so. Very short interruptions are shown apart from long ones.
- **What bridges a load:** a UPS that names it (`it_load`), or a battery at its bus with `takes_over_without_gap: true`, each with power and energy for the whole time.
- **Switch that fails to operate:** no relief. The state counts as without it.
- **Two ways to fail, counted once:** out of service (under repair) and failing on demand while in service, by condition 24. Failures count as unnoticed until the next test or demand, except the monitored share.
- **No unnoticed failures, no test interval needed:** with a failure rate of 0, or all failures monitored, the chance on demand is 0, and the result says so.

## Every reader

"Fused" means the two buses count as one while the switch is closed. An open switch always means: not connected.

| Reader | Closed switch | Open switch |
|---|---|---|
| Load flow `campus_flow._solve` | solved by pandapower; loading of the switch by current balance against `i_rated_ka`; two closed switches in a loop: current not determined, "not evaluated" by name | dead buses listed on the result |
| Transformer groups `trafo_groups` and with them sizing, N-1, held groups | groups by fused bus, so both sides are one group and share load | groups as today; the result says that no switching was assumed |
| Tap groups `campus_taps._graph` | an edge between the two buses; the merged group moves together | no edge; dead buses are left out of the voltage search |
| Fault level `campus_fault_levels` | solved by pandapower | solved by pandapower; a dead bus reads "no supply", never NaN |
| Fault level per position (new) | normal position, and each open switch closed on its own where the interlocks allow it, against the switchgear and the switch | the same table |
| Island load flow | solved by pandapower | a section without a source is named, instead of today's "voltage out of band" |
| Island fault level and relays `island_sc._nodes` | fused, by the helper that shorts bypassed capacitors | a relay whose fault bus is dead is "not evaluated", named |
| Unbalanced faults and earthing `island_sc_seq` | fused, in all three sequences | not connected; an isolated section without earthing is named |
| Harmonic scan, filter, sub-synchronous scan `harmonic_scan.branches` | fused | not connected |
| Compensation place `campus_reactive.compensation_bus` | first transformer's bus, as today | same; a dead bus is never chosen |
| Voltage check `campus_compliance._voltage` | as today | dead bus with load: fail, naming bus and switch; without load: not evaluated |
| Voltage control, voltage stability, motor start, restart, grid strength | solved by pandapower, one test each | same |
| Planning contingencies on lightsim2grid | already refused by name today (GC-01i) | no change |
| Investment C8 and optimiser `campus_invest`, `campus_milp` | refused by name in slice 3, supported in slice 4 | as today |
| PSS/E `.raw` and `.seq` | written as a zero-impedance branch, status 1, as a capacitor's bypass is | same, status 0 |
| PSS/E dynamic file | plant branch across a switch: refused by name | same |
| PowerFactory `.dgs` | `ElmCoup`, `on_off` 1 (issue GC-01q) | `ElmCoup`, `on_off` 0 |
| EMT network | written today as `bus_tie`, one test | written today with status 0, one test |
| EMT workbook | new sheet `switches`, only when the campus has one | same |
| Bundle, readback | switch names listed; no result compared | same |
| Ranking `ranking/campus.py` (own graph, lines 106 to 109) | refuses by the gate (S4) | same |
| Island hours `static/island_hours.py` (151 to 169) | refuses by the gate | same |
| Equipment schedule in `drivers/campus_study.py` (842 to 990), and its transformer lookup by bus pair (1472) | refuses by the gate | same |
| Backend `services/equipment_schedule.py`, `results_workbook/views_grid.py` | refuse by the gate | same |
| `cable_r.py`, `planning_criteria.py`, `strength_outages.py` | to be checked in slice 2, then in this table or on the list | same |

**The coupler's own fault duty.** With a fault on side A the switch carries what side B feeds, less than the bus total. I compute that from the branch currents on each side, not from the total.

## Formats

| Format | Carried | Named as not carried |
|---|---|---|
| Campus file | everything | nothing |
| PowerFactory, PSS/E | ends, name, position | control, minutes, times, test interval, failure data, interlocks, transfer-switch pairing |
| EMT workbook | everything | nothing |
| pandapower | import: the campus has none today | the format is not a campus format here |
| CIM | the code maps no CIM | not added |

**PowerFactory import.** An **open** `ElmCoup` leaves its two buses apart, so the draft can write it as a `tie` with `normal_position: open`, everything else assumed. A **closed** one has its buses merged at import, so its position can no longer be changed. The import keeps merging, and the draft names each merged coupler as left out. Keeping closed couplers apart would change existing imports: a later issue.

**Draft from the project.** A switch is written only for an open coupler that came in through an import. A PyPSA line or link is never turned into a switch.

**No switches:** no new key, column, sheet, ledger line or note appears. Golden tests compare results and every export byte for byte. Freshness needs no change: a run pins the hash of the campus file.

## Slices

Each is one PR of about 1,500 lines or fewer, tests first, with mutation checks.

| # | Content | Files | Waits for |
|---|---|---|---|
| 1 | Data, checks, library, interlock logic, positions. Not yet reachable from a file. | **`gridspine/schema/switches.py`**, **`tests/gridspine/test_switches.py`** | GO |
| 2 | The file key, net, dead buses, load flow, groups, taps, voltage check. Every other reader refuses by the one gate (S4), with its guard test. "Draft again" refuses by name (S7). | `ingest/campus.py`, **`static/switches.py`**, `campus_electrical_service.py`, `campus_flow.py`, `campus_taps.py`, `campus_compliance.py`, `campus_reactive.py` | 1 |
| 3 | Fault level both ways, relays, sequence networks, harmonics, island | `campus_sc.py`, `island_sc.py`, `island_sc_seq.py`, `island_flow.py`, `harmonic_scan.py` | 2 |
| 4 | Investment and optimiser | `campus_invest.py`, `campus_milp.py` | 3 |
| 5 | PowerFactory, PSS/E, EMT workbook; closes GC-01q for campus switches | `handoff/*` | 2 |
| 6 | Draft from an imported open coupler | `producers/campus.py`, `ingest/dgs_import.py` | #3074, #3075 |
| 7 | Editor, as a group of the campus file form, and the Guided line; see below | **`CampusSwitchesGroup.tsx`**, `CampusFileForm.tsx`, `campusFileForm.ts` | 3, #3037, source labels (SOURCE-FLAG-1), UX on words and sketch |
| 8 | One-line diagram, read-only, position by shape and word, not by colour alone | **`CampusOneLine.tsx`** | 7, the plan of P9a and P9b, so that there is one diagram, UX |

Slices 1 to 5 touch no file of #3037, #3064, #3074 or #3075. 

**Campus file after a solve** (answer of the GridSpine 02 session, 22 December; branch `claude/gridspine-coherence-02-03-campus-follows-solve`):

- `merge_campus` in `gridspine/producers/campus_merge.py` updates the file in place and keeps `switches` and `interlocks` as entered.
- It can remove a bus, transformer or cable that a switch or an interlock names. A check beside `_follow_lists` must refuse that by name. Part of slice 2, after that branch merges.
- "Draft again" (`campus_electrical_service.draft`) replaces the whole file and would drop both blocks. Refused by name in slice 2 (S7); carrying them over may stay in slice 6. That file is also touched by #3064. If the GridSpine 02 branch has not merged by then, slice 2 waits with the merge check or refuses that path by name.

### Slice 7, agreed with UX as direction (words and sketch still to come)

- Same Save and "not saved" state as the form it sits in. Guided shows one line, "2 switches · 1 normally open, 1 normally closed", with "Edit in Expert" and the way back; none without switches. A refusal shows in Guided too.
- Boards are lists with name and voltage; the second offers only boards at the same voltage and says so.
- First view: boards, position, control, minutes when manual. Ratings and failure data in a fold with the number of assumed values. Changing control swaps the fields and leaves no hidden value behind.
- Per load: "Longest interruption it rides through" and "Restart time", empty restart reading "Not entered".
- "Chance that it does not operate when needed", in %. No field keys. Label of the remote time: "Time from the fault until supply is back".
- A missing rating reads "Not entered", with "Without it, this switch's rating is not checked."
- Interlocks are editable here. A position one forbids is refused at the field, naming it and its members. Removing a member says which interlock it belongs to.

## Tests

- Coupler open and closed against a load flow by hand, and against one net with a single bus.
- Fault level both ways, just under and just over the rating; a missing rating is not a pass.
- Two transformers at 60 % on a closed coupler, one out: 120 %, fails.
- Dead bus as first and as later row, with and without load: never a pass.
- Main-tie-main: all three closed is refused as a normal position; the third position is never offered.
- Transfer switch: both sources never closed together; every export with a 12-character name keeps the two contacts apart.
- Limits: just under is complete, just over is refused by name.
- No name or default of one site type in the code or the texts (GENERIC-1); one campus without a data centre in the tests.
- Export and re-import: PowerFactory, PSS/E, campus file.
- Condition 26 with 0.01 failures per year, one year and 50 h: 0.004983 on demand, 0.0050405 with the repair share. No interval: 0.01, never 0. Rate 0 or all monitored: 0 without an interval. Very small values stay exact.
- A load without the new fields gives the same bytes as today; the missing values are listed only when the campus has switches.
- Every refusal by name. Every reader in the table with one closed and one open switch.

## Interface for the later packages

- `campus.switches`: one row per switch, the field names above, each number with its source.
- `check_switching(switches, interlocks, buses=, branches=, others=, campus_name=)`: reads both blocks. The functions below take its result, or the campus, which gets the same attributes in slice 2: `switches`, `interlocks`, `branches` (names of transformers and cables), beside its `name`.
- `failure_on_demand(row)`, `out_of_service(row)`: see the library section. The first gives `value`, `how` (`entered`, `test_interval`, `assumed`, `no_unnoticed_failures`) and `stands_for_years`.
- `switching_time_h(row)`: one time in hours for remote and manual, so that no reader converts units itself.
- `campus.load_interruption`: per load `ride_through_s` and `restart_time_h`, each with its source, missing where not entered; and the batteries that take over without a gap.
- `interlocks_hold(campus, position, out=())`: the test for one position, for each step of a sequence. The order of the steps is P3b's.
- `allowed_positions(campus, out=(), max_operations=None)`: every position the interlocks allow with the named elements out, with the operations it needs, that is the number of switches that leave their normal position. A name in `out` that is no switch, transformer or cable is refused. Deterministic order. **All or a refusal, never a shortened list:** above 1,024 positions or 100,000 tried combinations it refuses, naming the campus, the limit and `max_operations` as the way out. A transfer switch counts as three positions.
- `with_position(campus, position)` (slice 2, since it changes the net): a copy of the campus in that position, for the same load flow and fault level as the base.
- `position_fault_levels(campus, installed, island=False)`: the fault level table per position, with the grid connection out as well. It has its own, lower limit on solved positions and runs as a campus job, never inside a page read.

A new switch as an invest candidate is the same block added to a copy of the file. Its cost comes with that package.

## Questions

1. **One-line diagram.** None exists. UX: its own PR, after the pages P9a and P9b are planned, so that both share one diagram. Open: whether it stays in this package.

Answered: field names and interface (planning lead, 22 December); limits and values (Security, 22 December); remote switching time (SWITCHING-3, 22 December).

## Conditions of the GO: GK GridSpine (6), 22 December, on 37406cd4

For all slices. They replace W1 to W9.

- **S1.** (text of GK GridSpine (7), 22 December) Test interval and own chance per demand both entered = refused by name; interval alone = the formula; own chance alone = that chance; neither = 0.01 per demand, marked assumed, for couplers, ties and transfer switches alike. An entered chance is for the whole changeover (detection, control, every operation), not for one breaker, and replaces only the chance on demand: the out-of-service share stays beside it. It counts even when the failure rate is 0. No INL value is a default; they are guidance in the editor, and the help says so.
- **S2.** Correct the cross-check of the 0.01: the INL values are for one breaker and one operation; a changeover needs control and usually two operations, so "safe by a factor of 4 to 12" does not hold. Quote table and page.
- **S3.** Interlocks: an element that is out counts as open. Only switches are operated, never a healthy transformer to make a position legal.
- **S4.** ONE gate refuses a campus with switches for every reader not on an allow-list. A guard test fails when a module reads cables or transformers and is in neither the table nor the list. Missing from the table: ranking/campus.py (106 to 109), static/island_hours.py (151 to 169), the equipment schedule in drivers/campus_study.py (842 to 990) and its transformer lookup by bus pair (1472), backend services/equipment_schedule.py, results_workbook/views_grid.py. Check cable_r.py, planning_criteria.py, strength_outages.py.
- **S5.** Dead buses are found from the topology, not from NaN. An hour with dead load fails as a whole: grid exchange, reactive power, losses, transformer loading and sizing of that hour never read as a pass. Cover campus_taps.excursion, which reads NaN as 0.
- **S6.** Fault level: combinations of two or more switches closed at once read "not judged" until calculated on request. The ledger names that the peak (making) current is not checked.
- **S7.** "Draft again" would drop `switches` and `interlocks` silently from slice 2 on: refuse by name in slice 2; carrying them over may stay in slice 6. If GridSpine 02 has not merged by then, slice 2 waits with the merge check or refuses that path by name.
- **S8.** `takes_over_without_gap: true` only for a battery with grid-forming control; else refused by name.
- **S9.** Remote time 0.1 s counts now, so the result names it "assumed: automatic scheme with fast transfer; where a person switches from a control room, enter that time".
- **S10.** Without switches byte-identical on every template that drafts a campus, with the per-template table in the PR body.

One test each for S3 to S8 that fails without the rule.

**Load and battery fields** (planning lead, 22 December): `ride_through_s`, `restart_time_h` and `takes_over_without_gap` are on the campus units from slice 2, no stored default. Final switching text: `03-switching.md` on `claude/reliability-network-spec` @1365fa52; a chance of 0 also appears for an entered chance of 0 (N17).

**Ride-through:** 0.02 s for IT load (source as really read); other loads 0 s unless a source says more. Restart time empty and not counted unless entered.

**Checked on master 05ac647b, 22 December:** `campus_compliance._voltage` does pass a dead bus, and a dead bus listed first also hides a later voltage of 0.5 pu. No campus can reach it today: `build_campus` refuses a bus without a path to the connection point, and N-1 takes a transformer out only where another one joins the same two buses. Reproduced only by taking both transformers out by hand. The fix belongs to slice 2, which makes it reachable.

## Answers of GK A2 (7), 22 December, on 816e2c8d

- **The order (now S1) is settled:** an entered chance goes before the assumed 0.01; together with a test interval it is refused. The order may be coded.
- **Library values (now S2):** a transfer switch keeps 0.01 by default as well. The INL figures stay guidance. `ABT-FF`: 4 in 3,377 is 0.00118; 0.00133 is the mean the source gives for its fitted distribution (column "Mean"). Say which one is quoted.
- **N15 and N16** apply to remote switches for load that is not bridged, with `switching_time_s` / 3600 as the time in hours. Exact text: `03-switching.md`, kept by the planning lead.
- **`ride_through_s`:** no default for load that is not IT load; empty counts every interruption. As this plan has it.
- **`restart_time_h`:** if entered, it lengthens the same event in hours and energy, is shown as its own line, and applies to every interruption above the limit, not only to switched ones.
- **Battery:** bridges only with a field that says so; a missing field means it does not. As this plan has it.
