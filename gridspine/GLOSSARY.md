<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# gridspine

The engine behind the grid and campus studies. Every term below is defined by
the code at the cited location. Add a term when a spec needs one that is
missing; leave general programming concepts out.

## Language: switches in a campus

**Switch**:
An element that joins buses of one nominal voltage and that is operated: a
bus coupler, a tie or a transfer switch (`schema/switches.py`).
_Avoid_: breaker (a switch stands for the whole changeover, with detection and
control), the `net.switch` of pandapower without saying so

**Bus coupler, tie**:
A switch with two ends, open or closed. The two kinds follow the same rules.

**Transfer switch**:
One switch with two contacts that feeds a load bus from one of two source
buses, or from none. No position closes both contacts.

**Position**:
Where every switch of a campus stands, `{switch: position}`. The **normal
position** is the one entered in the campus file. Not: the tap position of a
transformer.

**Interlock**:
A rule that at most a number of its members (switches, transformers, cables)
are closed at once. A member that is **out** counts as open. Parallel
operation is allowed when no interlock forbids it.

**Switching time**:
From the fault until supply is back, for a remote and a manual switch alike.
_Avoid_: test interval, which is how often a switch is tested

**Failure on demand**:
The chance that a switch in service does not operate when it is needed, for
the whole changeover. **Out of service** is the share of time it is under
repair. The two are counted beside each other.

**Ride-through time**:
The longest interruption that a load survives (`ride_through_s`). Nothing is
filled in when it is not entered. Not: the fault ride-through of a grid code.

**Restart time**:
What a load needs after an interruption before it runs again
(`restart_time_h`), counted only when entered.

**Taking over without a gap**:
A battery with grid-forming control that carries the load at its bus through
the changeover (`takes_over_without_gap`).

**Switch reader**:
A module that reads a campus with switches correctly and is on
`SWITCH_READERS`. `refuse_switches` refuses such a campus for every other one.
