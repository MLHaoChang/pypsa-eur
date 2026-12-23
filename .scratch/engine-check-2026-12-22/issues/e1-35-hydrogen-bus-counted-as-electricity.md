<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-35 A bus named "hydrogen" or "h2" counts as electricity

Status: ready-for-agent
Rank: B proposed (wrong figures on a user's own project; no shipped template)
Found by: the builder of E1-29, in the function itself, not yet in a full study

`site_peak.electric_bus` knows the carrier "H2" but not "hydrogen" or "h2". A bus with such a name counts as electricity in the site peak, in the energy hub setup and, with #3249, in the cost per MWh.

**Do:** one list of carrier names for the whole app, compared without regard to case, used by every place that asks whether a bus is electric or carries hydrogen. Look for the same gap with heat, gas, ammonia, cooling and water.

**Done when:** one test runs the same small hub with "H2", "h2" and "hydrogen" and gets the same peak, setup and cost; a bus whose carrier the app does not know is named to the user, not silently counted as electric; the nine templates are unchanged.
