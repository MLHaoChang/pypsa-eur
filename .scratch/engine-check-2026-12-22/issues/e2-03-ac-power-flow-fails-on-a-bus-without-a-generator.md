<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-03 The AC power flow fails with the message "None" on the shipped data-centre, hydrogen and microgrid templates

Status: fix in #3152 (open)
Rank: C
Size: S

**What.** A part of the network that hangs only on a link (a hydrogen, DC, heat or behind-the-meter bus) and has no generator of its own makes PyPSA 1.1.2 stop with `KeyError: None`. The whole flow fails, for the AC part too. The check before the run gives no error, so with "Load flow after the solve" on, the optimisation finishes first and Stage 2 then fails with the condition "None".

`eh_datacenter`, `eh_h2_hub` and `eh_microgrid` fail as shipped (24 hours). The smallest case: two buses, a line, a load, and one more bus fed by a link. A `Store` on that bus does not help. A bus without a link and load of its own is a second form.

**A second cause, same effect.** Two separate AC parts, one with only lines and one with only transformers: `KeyError: 'Transformer'` (or `'Line'`, whichever part PyPSA solves second). Two parts with the same branch types solve correctly.

**Who sees it.** Anyone who switches on Load flow for a hub, data centre or microgrid.

**Line.** `pypsa-gui/backend/services/ac_pf_service.py:556` (`run_pf` on the whole network); the check is `services/validation_service.py:1193`.

**Fix.** Solve only the parts that have an AC branch, each by itself, and report buses fed by links as "not an AC bus". Until then, refuse beforehand and name the bus.

**Test.** The three templates and the two smallest cases converge, with the AC part equal to the same network without the extra bus.
