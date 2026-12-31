# Needs made from arrivals, calls and counts

Status: ready-for-agent
Blocked by: -
Size: 2 PRs
Can start before the new pages: yes: the calculation has no page of its own; task 47 puts it on the page

Package B4 of `../plan.md`, step 2 of its order. Builder track: **Needs from counts**. Led by: planning lead. Reviewed by: GK A2, SP18.

## What

Owner (ARRIVALS-1): the hourly need is made from calls or arrivals. Tasks 69 and 71 are "data only" and need this first.

Checked on master 01dbd662: `services/profile_gen/load_archetypes.py` makes loads from ready shapes; nothing makes one from arrivals. The readers' figure: a depot's peak is 1.8 to 2.7 times the mean, the ready shape gives 1.15.

New kinds in `profile_gen`, beside the ready shapes, with the same way of storing and applying a series:
1. **Vehicles:** number a day, arrival times (list, log or window), stay time, energy per stop (km x kWh per km), charger size, way of charging (on arrival, spread over the stay, cheap hours by a given price).
2. **Ship calls:** list of calls or number a year with berths, power per ship class, connecting time, time without shore power at both ends.
3. **Cranes and reefers:** moves x kWh per move with the part fed back; plugs in use x kW with a summer factor.
Each keeps its inputs beside the series, so that a change of the count makes the series again. A random spread has a stored seed. The peak inside an hour is given beside the hourly value: the connection and the chargers are judged by it, and the page says that energy is calculated by the hour.

## Done when

- 20 trucks, 200 km, 1.2 kWh/km, all on 50 kW chargers from 18:00: 4,800 kWh, 1,000 kW from 18:00 to 22:00, then 800 kWh in the fifth hour. By hand.
- One ship of 2 MW, 24 h at berth, 1 h without shore power at each end: 44 MWh.
- The energy of the series equals the energy of the counts, for each kind.

## Takes in

ARRIVALS-1; "Arrivals", "Ship calls", "Cranes", "Sub-hourly peaks" of the template review

## Not in it

Moving single vehicles to help the site (later). The page (task 47), the two templates (69, 71). Steps shorter than an hour in the plan.
