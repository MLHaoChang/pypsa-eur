<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 23 Control strategy: wrong message, and no fault level with a single connection

Status: in work, session_01G7qCuk8dbJsgmCxNDNx1Uh, from master; plan of the builder before: `nine-sites/run.md` on `claude/one-connection-checks`, last section
Size: S
Review: GK GridSpine, second pass
Blocked by: -
Found by GK GridSpine (7), 22 December 2026, master 05ac647bcb3a6a3323a5d8cd3b23f4e810d82055; it ran the case, I did not.

**A. Wrong message.** After a finished study the microgrid and the hybrid plant say "Run the campus study first". `services/control_strategy.py:397` returns `not_run` whenever `campus_strength.csv` is missing. The run has recorded the reason in `campus_strength.json` ("not evaluated") or `strength_error.json`, and nobody reads it.

- Show the recorded reason under a state of its own. `not_run` only when there was no run.
- The fixed sentences in `controlStrategyWords.ts` and `views_grid.py:397` need the new state. UX sees the words.
- Microgrid: its connection is normally open, so strength against the grid does not apply. That is right; only the message is wrong.

**C. No fault level with a single connection.** Hydrogen hub: "incomplete", though the intact fault level is 1,458 MVA. `strength._worst` looks only at outages, and the single transformer's outage cuts the bus off.

- `_strength` in the service takes the smallest value over intact and all outages, as the rerun in `gridspine/static/control_strategy.py` does, and names the outage that cuts the bus off.
- Ammonia and the concentrator show the same state; check them.

**Tests:** a study that failed on strength, one where it does not apply, one never run: three different answers. One transformer: the intact value, and the outage named. Two transformers: as today.

The PR carries the table of all nine templates, before and after.

## Conditions of GK GridSpine (7), GO for a builder

1. Order of the answers: no run; unknown or out of date; the recorded reason. An old reason is never shown as current.
2. The intact value is used only where the row names outages that cut the bus off. A missing worst case without one stays "incomplete".
3. Checked: ammonia (1,458 MVA) and the concentrator (110 MVA, first period) have the same cause.
