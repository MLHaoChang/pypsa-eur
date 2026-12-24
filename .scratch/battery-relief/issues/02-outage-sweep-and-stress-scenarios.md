<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02: Apply the battery rule in the outage sweep and the stress scenarios

Status: needs-triage

The outage sweep and the stress scenarios solve the dispatch again with a unit or a connection out. A battery helps there from the first hour, also without a stated automatic control. The reliability simulation counts it only with one (BATTERY-RELIEF-2), so the two can disagree about the same outage. Today the sweep says so: "Here the batteries help in every outage, also without a stated control."

**Wanted:** a rule for these solves. The dispatch model sees the whole horizon, so it can also prepare for an outage it should not know of; a limit on the battery's discharge in the first hour does not settle that.

**Where:** `services/adequacy/sweep.py`, `services/adequacy/stress.py`.
