<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 03 Switching in an outage state (package P3b, used by P4)

Status: needs-info; conditions agreed, waits for issue 02 and the switch data
Size: M
Review: GK GridSpine, GK A2
Waits for: issue 02 (P3), the switch data ("Switches in the electrical model")

Owner rules: SWITCHING-1 to SWITCHING-3, in `../../integrated-design/packages.md`. This file holds the agreed conditions, numbered on from issue 02. It replaces every earlier text of 16 to 26 and N15 to N17. Agreed by GK GridSpine (6) and GK A2 (7) on 22 December 2026, SWITCHING-3 included.

Two times that must not share a name: **switching time** runs from the fault until supply is back; **test interval** is the time between two tests of a switch.

## Conditions of GK GridSpine

**16. Data per switch.** Two ends or sources, normal position, control `remote` (default) or `manual`, minutes for a manual one, failure rate per year and repair time, test interval T, and the share of failures that is monitored (0 if not entered), interlocks, rated and short-time current, each with a source label.

- A missing T stays missing in the file and is never saved as 0. T that is zero, negative or not finite is refused by name. A failure rate of 0 needs no T.
- Manual without minutes: refused, or not credited by name; never a silent 0. A remote switch takes no minutes but a switching time in seconds, from the fault until supply is back; default 0.1 s, assumed, named as an automatic scheme with fast transfer.
- A default control or library failure rate is assumed. Missing failure rate or rating: library value marked assumed with a public source, or the switch is not credited and is named.
- Drafts never invent a switch. Unknown fields and a missing bus are refused. A file without switches gives byte-identical results.

**17.** Each state is judged before and after switching; both are stored. The switched one counts only if its AC flow holds every limit, with conditions 1 to 11.

**18.** Every position the interlocks allow, up to a stated number of operations with a measured reason. Tie-break: least interrupted energy, then fewest operations, then name. If none holds, the smallest cut over all positions, the normal one included.

**19.** Interlocks are checked at every step of the sequence. A forbidden parallel is never passed through. Closing onto a live island needs a sync check in the data, else only a dead bus is picked up.

**20.** Fault level with the coupler closed at every bus, by the rule of `campus_fault_levels` and its `judge`, against switchgear and switch. Exceeded: position forbidden. Missing rating: not judged. In an island, island fault levels. Protection that no longer sees the fault is named.

**21.** The failed element is isolated first. A bus or coupler fault takes out both sides. The ledger names the elements whose own fault is modelled.

**22.** Switching time runs from the fault until supply is back, for remote and manual switches alike, judged per load.

- *Bridged load:* a UPS, or a battery that takes over without a gap, at that bus has power and energy for the whole time. No interruption. A battery bridges only with grid-forming control, and with its stored energy of that hour, shared among all loads it carries. A board it keeps alive is a live island: closing onto it needs the sync check of 19. A battery that takes over with a gap does not bridge; its gap is the interruption.
- *Unbridged load* that is dead or cut before switching is interrupted for the switching time. It counts in hours and energy, and as one event, if the time is longer than the load's **ride-through limit**; then the whole time counts, not only the part above it. The limit is a field per load. 20 ms (ITI curve) is offered in the editor for computer load, never filled in unasked. A load without a limit: every interruption counts, and the result says so.
- *Restart time* after supply is back is an optional field. Left out, it is not counted, and the result says so. Entered, it lengthens the same event in hours and energy, on its own line, after every interruption above the limit, not only switched ones.
- *Short and long interruptions* are shown apart, never only as a sum. The boundary is a labelled, changeable setting: 3 minutes, EN 50160 (the builder checks the clause). It only sorts the display; a goal on outage frequency counts both.
- Manual steps in a row add up; in parallel, the longest counts.
- Not counted, and the result says so: voltage dips during the fault itself, and the second interruption when a transfer switch goes back to its normal position.

**23.** Hours = outage rate x switching time as the check value for short times, not `P_b` alone; N15's form is the exact one. Both kinds of switch, and unit outages that trigger a switch too. Events = rate of the outages that leave unbridged load dead or cut before switching, for longer than the ride-through limit, whether or not the switch then works. One outage is one event; a failed switch gives one long event, not a short and a long one. A time shorter than a step is never rounded up to the step or down to 0.

**24.** A failed switch, remote or manual, gives no relief for that outage.

- Out of service: q = λ × repair time / (8760 h + λ × repair time), λ being all its failures per year. Its own branch state in S4.
- Fails on demand while in service: p = 1 - (1 - e^(-uT))/(uT), T in years, u = λ × (1 - monitored share); p = 0 for u = 0. Applied only in the states where the switch is in service.
- Where the out-of-service state is not simulated, one chance is used: p + λ × repair time / 8760, at most 1. Never both.
- Order for p: T entered = the formula; else a chance per demand that the user enters for the whole changeover, with its label; else 0.01 per demand, assumed (`bop.PROTECTION_FAIL_TO_TRIP_PROB`), for couplers, ties and transfer switches alike. T and a chance both entered: refused by name. An entered chance replaces only p; the out-of-service share stays beside it. It counts even when the failure rate is 0. A value for one breaker alone is not the chance for a changeover that also needs detection, control and a second operation. The INL figures are guidance in the editor, no default.
- If the relief is not judged, the upper end counts it as no relief.
- No T is needed when u = 0 (rate 0, or all failures monitored) and no chance is entered: p = 0, not 0.01.
- Where 0.01 is used, the result names the test interval it stands for, about 0.02 / u years (u = 0.01 per year: about 2 years), so a high entered rate does not hide behind it.
- Alternatives (any one of several switches gives the relief) that are tested together: average the product over the interval, or use a safe upper value and name it. For n equal ones with small uT the average is 2^n/(n + 1) times the product of the averages. Where p is the assumed 0.01, multiply by that factor. Switches that are all needed may be treated as independent; that is slightly on the safe side.
- The result says that failures count as unnoticed until the next test or demand.
- A closed switch that fails under load is a separate branch outage.

**25.** Closing the normally open connection tie is such a switching; if the simulation already credits the import, it counts once.

**26. Tests.** Two half-loaded transformers (holds), two at 60 % (120 %, does not); an interlock that forbids the only good position; fault level just under and over; a UPS that bridges and one that does not, lasting just under and just over the minutes; p = 0 and p = 1; brute force over all positions on the small net; a manual and a remote switch with the same time give the same result; failure rate 0 equals the switched state where no chance is entered; two manual steps in a row; 0.1 s at 1 outage a year gives 0.1/3600 h/yr and 1 event; a time just under and just over the ride-through limit; a battery with and without a gap; one without grid-forming control does not bridge; closing onto a battery-fed board without a sync check is refused; a failed switch gives one event; restart time left out and entered. With λ = 0.01 per year, T = 1 year, repair 50 h:

- 0.004983 with the out-of-service state, 0.0050405 without it;
- two alternatives tested together: 0.0000331, not 0.0000248;
- two switches both needed: 0.009934 exact, 0.009942 if treated as independent;
- no T: never 0.000057 and never 0;
- all failures monitored: only the out-of-service state is left.

## Conditions of GK A2, for S4 (P4)

**N15.** Applies to both kinds of switch, for load that is not bridged. T_sw is in hours, from either field. Switching time is part of the outage state, never on top. Failures per year = 8,760·q/r. `P_sw = q/r · r·(1 − exp(−T_sw/r))`; the rest, `q − P_sw`, is the switched state. With a ride-through limit L below T_sw the counted hours are `rate · [L·e^(−L/r) + r·(e^(−L/r) − e^(−T_sw/r))]`; a test with a limit uses that, not `P_sw`. The phase is judged on the network before the switch. No phase if the network holds without switching. With two branches out the phase belongs to the one that comes last, weighted by rate. The interruption lasts min(T_sw, length of the outage) and is compared with the ride-through limit. It counts with its real length, only in time that is not already short of supply. If load stays cut after the switching, or the switch fails, the interruption and the rest are one event, not two. Bridged only if power and energy cover it. Tests, with a mutant each: T_sw = 0 with p = 0 and p = 1; T_sw much longer than r; an outage shorter than T_sw; a switch that relieves only part of the load gives one event; with T_sw to 0 the hours go to 0 and the events do not, until T_sw reaches the ride-through limit.

**N16.** For both kinds of switch and load that is not bridged. After a unit failure the phase comes from the drawn event, not also from a formula. A unit already out at the start is no event. None drawn is no proof of none. Small fleets: use the rate, and say which.

**N17.** Failure on demand follows condition 24, for remote and manual switches alike. A failed switch gives no relief for the whole outage, unless sourced data say otherwise. A state in which the switch is itself out of service is not split again. Several switches combine as 24 says: alternatives tested together by the average over the interval, switches that are all needed as independent. A shared control is a named common cause and fails all its switches at once. A chance of 0 appears only for an entered rate of 0, when all failures are monitored, or for an entered chance of 0, which is accepted as the user's value and named. The result says so. Tests: those of 26; p = 0 equals the switched state; p = 1 equals no switch; a shared control with two alternatives gives the control's own chance, not a product. One mutant for each.

## Method in S4, agreed with GK A2

With branch outages inside the simulation (`../../integrated-design/branch-outages.md`), a switch is a first step of its outage with its real length, down to 0.1 s, and `P_sw` is the test value. The unnoticed failure is drawn along the test interval; the factor 2^n/(n + 1) of 24 becomes the test value.
