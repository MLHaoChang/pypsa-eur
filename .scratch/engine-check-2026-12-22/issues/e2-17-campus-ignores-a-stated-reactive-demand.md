<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-17 The campus study ignores a load's own reactive demand

Status: ready-for-agent
Rank: B
Size: S

**What.** A user can give a load a reactive demand (field "Reactive demand", `q_set`), as a value or as a profile. The campus draft does not read it. Every load gets power factor 0.98, tagged "assumed", and the list of what the draft left out does not name it.

Example: the cooling load of the template `eh_datacenter`, 14 MW, given 9.9 Mvar (power factor 0.82). The campus file says 0.98, which is 2.8 Mvar.

**Who sees it.** The campus file, and from there the campus voltages, transformer loading and size, reactive exchange, compensation and grid-code table. The project's AC power flow does use the 9.9 Mvar, so the two load flows of one project disagree. The field's hint says "used by the AC power flow only", which is right for the campus study, but the sizing of converters and STATCOM in the optimisation reads it too (`solver/pcs_statcom.py`).

**Line.** `gridspine/producers/campus.py:538`, `:814`, `:897` (`LOAD_PF` for every load; `q_set` is read nowhere in the file).

**Direction.** The same rule as E2-14, in one function: a stated value gives the power factor at the load's peak, tagged as the project's; without one the assumed default. A "Draft again" then keeps what the user typed on the load.

**Test.** The example: 9.9 Mvar at 14 MW reaches the campus file as power factor 0.82, not tagged "assumed"; without a value it is the default and tagged.
