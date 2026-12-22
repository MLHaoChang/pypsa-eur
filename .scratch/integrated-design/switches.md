<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Switches in the campus electrical model: plan

Status: needs-triage (waiting for the GridSpine gatekeeper's GO)
Review: GK GridSpine, UX (editor), Security (file fields)
Read with: `handoff.md` (conditions 16 to 26 and their changes) and `packages.md`, both on `claude/reliability-network-spec`.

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
      switching_time_s:   {value: 0.1,     source: assumed}   # remote only
      failure_on_demand:  {value: 0.0019,  source: assumed}   # chance per operation
      failure_rate_per_year: {value: 0.0036, source: assumed}
      repair_time_h:      {value: 83,      source: assumed}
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
- **A transfer switch is one element with two contacts** that are never closed together. In the net it is two bus-bus switches, `TS-1~1` and `TS-1~2`.
- `ik_rated_ka` has the name the buses already use.
- A missing optional value takes the library value and is listed as assumed. **A missing rating has no library value:** it is stored as missing and its check reads "not evaluated".

### Library values, all `assumed` and changeable

| Field | Value | Source |
|---|---|---|
| `switching_time_s`, remote | 0.1 s | ABB, 30 ms High Speed Transfer System, product description, p. 5: under 100 ms in total with conventional breakers and automatic transfer. The same document gives 30 ms for its fast system. |
| `failure_on_demand`, up to 1 kV | 0.000857 | INL/EXT-21-65055 (2020 update), Table 1, `CRB-FTOC-480`, mean (25 failures in 46,176 demands) |
| above 1 kV to 10 kV | 0.00264 | same, `CRBMV-FTOC` (4.16 and 6.9 kV), 57 in 50,897 |
| above 10 kV | 0.00190 | same, `CRBHV-FTOC` (13.8 and 16 kV), 17 in 9,198; above 16 kV carried over |
| automatic transfer switch | 0.00133 | same, `ABT-FF`, 4 in 3,377 |
| `failure_rate_per_year`, `repair_time_h` | 0.0036 per year, 83 h | IEEE Std 493-1980 Table 24, the row `BOP_LIBRARY["mv_switchgear"]` holds. A test keeps the two equal. |
| `manual_minutes`, offered by the editor | 60 min | The 1.0 h switching time of the Billinton and Allan test system. **From memory, not opened yet:** confirmed in slice 1, else labelled engineering judgement. |

The INL figures come from US nuclear plants, which test their breakers often. The label says so.

### Refused, each naming the switch and the field

Unknown field or kind; missing bus; both ends on one bus; two ends at different nominal voltages (open or closed); `normal_position` missing or unknown; a number that is negative, not finite or not tagged; a chance above 1; manual with no minutes or 0; minutes on a remote switch or seconds on a manual one; an interlock with an unknown member, fewer than two members or `max_closed` outside 1 to members minus 1; a normal position that breaks an interlock; a name already used by another element. A bus that no position can connect to the grid connection point stays refused as today.

A file without `minutes` for a manual switch is refused; the editor fills in the 60 minutes, labelled, when the user picks manual. That satisfies both the owner (a labelled default) and the gatekeeper (never a silent 0).

### Rules stored with the data (glossary and `gridspine/schema/switches.py`)

- **Remote switch that operates:** no outage in the reliability figures. Its switching time is shown beside the result.
- **Manual switch:** interrupts the load that is dead or cut for its minutes, except load that a UPS or battery at that bus carries for the whole time.
- **Switch that fails to operate:** no relief. The state counts as without it.
- **The two failures are different:** `failure_on_demand` is the chance that it does not operate when called. Rate and repair time give the share of time it is out, `rate x repair / (8760 h + rate x repair)`. The reliability package combines them and counts a failed switch once.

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

**The coupler's own fault duty.** With a fault on side A the switch carries what side B feeds, less than the bus total. I compute that from the branch currents on each side, not from the total.

## Formats

| Format | Carried | Named as not carried |
|---|---|---|
| Campus file | everything | nothing |
| PowerFactory, PSS/E | ends, name, position | control, minutes, times, failure data, interlocks, transfer-switch pairing |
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
| 2 | The file key, net, dead buses, load flow, groups, taps, voltage check. Every other reader refuses by name. | `ingest/campus.py`, **`static/switches.py`**, `campus_flow.py`, `campus_taps.py`, `campus_compliance.py`, `campus_reactive.py` | 1 |
| 3 | Fault level both ways, relays, sequence networks, harmonics, island | `campus_sc.py`, `island_sc.py`, `island_sc_seq.py`, `island_flow.py`, `harmonic_scan.py` | 2 |
| 4 | Investment and optimiser | `campus_invest.py`, `campus_milp.py` | 3 |
| 5 | PowerFactory, PSS/E, EMT workbook; closes GC-01q for campus switches | `handoff/*` | 2 |
| 6 | Draft from an imported open coupler | `producers/campus.py`, `ingest/dgs_import.py` | #3074, #3075 |
| 7 | Editor: list, add, change, remove; position, control and assumed values visible | **`CampusSwitchesSection.tsx`**, `campusFileForm.ts`; one line in `CampusElectricalPanel.tsx` | 3, #3037, UX |
| 8 | One-line diagram, read-only, position by shape and word, not by colour alone | **`CampusOneLine.tsx`** | 7, UX |

Slices 1 to 5 touch no file of #3037, #3064, #3074 or #3075. GridSpine 02 changes how the campus file follows a solve: it must keep `switches` and `interlocks` as entered. I agree that with its session before slice 2.

## Tests

- Coupler open and closed against a load flow by hand, and against one net with a single bus.
- Fault level both ways, just under and just over the rating; a missing rating is not a pass.
- Two transformers at 60 % on a closed coupler, one out: 120 %, fails.
- Dead bus as first and as later row, with and without load: never a pass.
- Main-tie-main: all three closed is refused as a normal position; the third position is never offered.
- Transfer switch: both sources never closed together.
- Export and re-import: PowerFactory, PSS/E, campus file.
- Every refusal by name. Every reader in the table with one closed and one open switch.

## Interface for the later packages

- `campus.switches`: one row per switch, the field names above, each number with its source.
- `allowed_positions(campus, out=(), max_operations=None)`: every position the interlocks allow with the named elements out, with the operations it needs. Deterministic order.
- `with_position(campus, position)`: a copy of the campus in that position, for the same load flow and fault level as the base.
- `position_fault_levels(campus, installed)`: the fault level table per position.

A new switch as an invest candidate is the same block added to a copy of the file. Its cost comes with that package.

## Questions

1. **One-line diagram.** None exists. Recommended: a simple read-only one in slice 8, after the editor. Alternative: leave it out of this package.
2. **For the planning lead:** are the field names and the four functions right for P3b, P4, P5 and P7? Sequence and interlock checks at each step (condition 19) are P3b's; is `allowed_positions` enough for it?
3. **Remote switching time.** 0.1 s is right for an automatic scheme with fast transfer. Two cases it does not cover: a scheme that waits for the voltage to decay or for a generator to start takes longer, and an operator who switches from a control room needs minutes to decide. Under the owner's rule neither counts as an outage. Computer load without a UPS typically trips after about 20 ms without voltage (ITI curve). Recommended: keep the rule, define the remote time as "from the fault to the supply being back", and flag load without a UPS where that time is above 20 ms.
