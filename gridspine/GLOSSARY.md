<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# gridspine

The engine behind the grid and campus studies. The terms for switches are
defined by `schema/switches.py`. Add a term when a spec needs one that is
missing; leave general programming concepts out.

## Language: switches in a campus

**Switch**:
An element that joins buses of one nominal voltage and that is operated: a
bus coupler, a tie or a transfer switch.
_Avoid_: breaker (a switch stands for the whole changeover, with detection and
control), the `net.switch` of pandapower without saying so

**Bus coupler, tie**:
A switch with two ends, open or closed. The two kinds follow the same rules.

**Board section**:
One of the two parts of a switchboard that a bus coupler joins. A fault takes
away one section with everything on it; a load with a second feed changes over
to the other.
_Avoid_: half board, busbar

**Transfer switch**:
One switch with two contacts that feeds a load bus from one of two source
buses, or from none. No position closes both contacts.

**Position**:
Where a switch stands; of a campus, where every one of its switches stands.
_Avoid_: position for the tap of a transformer without saying so

**Normal position**:
The position that is entered in the campus file.

**Interlock**:
A rule that at most a number of its members (switches, transformers, cables)
are closed at once. A member that is out counts as open.

**Switching time**:
From the fault until supply is back, for a remote and a manual switch alike.
_Avoid_: test interval, which is how often a switch is tested

**Failure on demand**:
The chance that a switch in service does not operate when it is needed, for
the whole changeover.

**Out of service**:
The share of time a switch is under repair, counted beside its failure on
demand.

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
A module, or a single study of `campus_study`, that reads a campus with
switches correctly and is on `SWITCH_READERS`. A module that builds a campus or reads its transformers or
cables, and is not on it, refuses such a campus (`refuse_switches`). A function
that takes a built campus and does not know switches does the same
(`refuse_built`).

**No supply**:
The state of a bus without a closed way to the grid connection. With a unit
that draws or feeds power on such a bus, the hour has no result (a cut hour,
`HourFlow.no_supply`); without one, the bus is only not judged
(`HourFlow.not_supplied`). In code such a bus is dead (`dead_buses`).
_Avoid_: did not converge (no load flow was tried)
