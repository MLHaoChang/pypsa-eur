<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-16b — Lost production does not count what the units catch up after the outage

Status: needs-triage (the simplification is named beside the figure since #3430)
Rank: C
Area: E4

**What is left out.** Once the last unit is back, the lost-production figure counts nothing more
(`pypsa-gui/backend/services/adequacy/process_loss.py`, `_Lag`). In truth the tank is then still below its plan:

- Units with spare capacity refill it, so the next outage finds it as planned. That is what the figure assumes.
- Units that already run at full load never refill it. The planned level is lower from then on, and a later hour in
  which the plan empties the tank misses its delivery.

So the figure is too low for a site without spare capacity, by at most the output lost that the tank covered. That
output is shown beside the figure as "all output lost".

A second simplification sits in the same place and errs the other way: a tank with a standing loss loses less while it is
below its plan, and that is not credited. Such a figure is flagged as conservative. The shipped templates have no such
product tank.

**What to build.** Each unit's spare capacity in the hours after the outage refills the tank; what is still missing when
the plan next needs the full level is not delivered. The solved dispatch and the units' limits give both.

**Test.** One unit of 5 t/h at full load, tank 120 t that the plan empties once a week, outage 24 h: 120 t are missed at
the end of the week. With 10 % spare capacity it refills 0.5 t/h.
