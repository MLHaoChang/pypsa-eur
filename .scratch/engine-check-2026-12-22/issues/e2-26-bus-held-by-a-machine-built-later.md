<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-26 A bus whose only machine is built in a later period is held at its set voltage before that

Status: ready-for-agent
Rank: to be decided (found while reading #3418, not measured yet)
Size: S

**What.** The app's AC power flow takes the kind of a bus (voltage held or not) for the whole network, not per investment period. A bus whose only voltage-holding machine is built in a later period is therefore also held at that machine's set voltage in the periods before, where nothing there can hold it.

**Was there before.** The same on master before #3418. #3418 counts only machines in service for the reactive limits; it does not change which buses are held.

**What remains to do.** Write the failing test first: two periods, a bus with one machine built in the second, and compare the first period's voltage with a network without that machine. Then rank it and look for a shipped template that is affected.

**Lines.** `pypsa-gui/backend/services/solver/pf_reactive.py` `pypsa-gui/backend/services/solver/pf_seed.py`, `pypsa-gui/backend/services/ac_pf_service.py`.
