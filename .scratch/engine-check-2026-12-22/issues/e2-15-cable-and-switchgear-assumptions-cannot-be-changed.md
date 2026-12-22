<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-15 The assumptions behind cable and switchgear ratings are shown but cannot be changed

Status: ready-for-agent
Rank: C
Size: S

**What.** The equipment schedule lists its assumptions, each tagged "assumed": cable derating 0.8, voltage drop 3 %, power factor 0.95, fault clearing time 1 s, conductor, decay factors 1, rated duration 1 s. The study request has no field for any of them, and the service never passes them on, so a user who knows the site's values cannot enter them.

The clearing time alone decides cables: the withstand section grows with its square root, so 1 s asks for 2.2 times the section that 0.2 s asks for.

**Line.** `pypsa-gui/backend/services/campus_electrical_service.py:2817` (`rate_campus(work, kept, criteria=criteria)`: `switchgear` and `cables` keep their defaults); the request model in `routers/campus_electrical.py:118`.

**Fix.** Fields in the study settings with the present values as suggestion, a source for each, and a way back to the suggestion. The run then keeps them. Related: E2-10 (which rule the investment uses).

**Test.** A clearing time of 0.2 s in the request gives the smaller section and appears as "typed" in the schedule.
