<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-34 Gensets without an efficiency, so their CO2 is too low

Status: ready-for-agent
Rank: A (finance gatekeeper)
Found by: the builder of E5-31

The general site (`eh_site.py`), the microgrid and the staged microgrid add their gas and diesel gensets without an efficiency, so PyPSA takes 1.0. The carrier's CO2 is per MWh of fuel (gas 0.20 t, diesel 0.27 t). A diesel genset then emits 0.27 t per MWh of electricity instead of 0.27 / 0.35 = 0.771 t, a gas genset 0.20 t instead of 0.20 / 0.41 = 0.488 t (0.417 t once E5-31 makes it a gas engine). The running cost is not affected: it is given per MWh of electricity. A CO2 price or a CO2 limit counts too little as well.

**Do:** give every such unit the library's efficiency, the standing ones included, and list it as assumed. Every CO2 total names the units that still state none, and so does the check before a run.

**Not in it:** the plain network examples (3-bus, IEEE 14-bus) keep their coal, gas and oil units without an efficiency; the total and the check name them. The CO2 figures of a single asset, the study mix and its ranking, and the headline card of a CO2 limit don't carry the sentence yet; the check before their run does. Emitting links are in no CO2 total, as before. Studies saved with a CO2 figure get their out-of-date sentence with the study rules of #3177.

**Done when:** a test shows CO2 per MWh of electricity = carrier CO2 / efficiency for both fuels in every template that has gensets, and the solved plans are unchanged.
