<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 44 A sea cable as second supply, only when switched on (SEA-CABLE-1)

Status: ready-for-agent after 37 and 38 PR 1
Size: S
Review: GK A2, GK finance, UX
Blocked by: 01 (#3351), 37, 38 PR 1 (its offer of further units)

**Goal:** On a site that runs without a grid, the search may offer a supply from the mainland through a sea cable as a standby. Only if the user has switched it on.

**Owner, 24 December:** a project setting, off at first; the user enters length and price.

## Background

The two microgrid templates have a link to the mainland of 20 MW that is open by definition (`p_max_pu` 0). All reliability figures count it as nothing. As a standby it can replace engines, but it changes what the site is meant to be. Hence the switch.

## Conditions

1. **Off is the default and changes nothing:** results byte-identical to before. Off, the cable is not offered and not mentioned as missing.
2. **For any site without a grid supply,** found from the network (`site_facts`: grid state), never by template name. On a site that has a grid, the setting says "does not apply".
3. **Entered by the user, empty at first:** length in km, price in EUR, rating in MW, and whether a cable stands already. For a standing cable the price may be 0, but it has to be entered. Rating: proposed from the link where the network has one. Without length or price the cable is not offered, and the page names what is missing.
4. **It is a standby.** It carries nothing while the site's own units serve the load. In an hour that would be short it supplies up to its rating after losses. The energy then costs the mainland supply's price in the network.
5. **Failure data, all marked assumed, the user can change them:**
   - Cable, unfavourable value: **6.5 h/yr per km** (GK A2, the table in issue 38). It is the one that decides "reached".
   - Usual value: open, GK A2 gives it with the review. Found so far: 0.12 to 0.32 failures per 100 km and year for Norwegian sea cables, called very uncertain there (CIRED 2019, read as a search summary only, so check it in the paper). No repair time was found with it. 0.32 per 100 km and 6.5 h together would mean 2,030 h per repair, about 85 days.
   - The mainland's own supply: outages as for any grid connection, a value the user enters. Empty: "not decided", naming it.
   - The bay on the site's board and the bay at the far end: as every other bay.
6. **The change-over is an interruption.** With an open standby each use begins with a short outage, unless the site's units carry on. It counts where the number of outages is judged (issue 04).
7. **Counted once:** a fault of the board section the cable feeds takes it out too (issue 37's layout).
8. **Costs:** the user's price as an asset of 40 years, upkeep as for cables in the library, plus two bays from the library. The price is the user's, so this part never blocks "cheapest".
9. **Grid checks:** with the cable closed, the site is a grid connection for that time. Until these checks run (issue 09): "Not checked: operation with the sea cable closed."
10. The best design without the cable always stands beside the best one with it.

## Tests, each with a mutant that fails it

- **By hand:** a constant load of 5 MW, one 5 MW engine out 5 % of the time, a cable of 5 MW without losses, the mainland always there, no boards. Without the cable 8,760 x 0.05 = 438 h/yr.

  | Length | Cable out, h/yr | Hours short: 0.05 x that |
  |---|---|---|
  | 10 km | 65 | **3.25**, goal of 3 missed |
  | 5 km | 32.5 | **1.625**, reached |

  Mutants: length ignored; the cable never fails.
- The same with the mainland out 87.6 h/yr as well (1 %), independent: at 5 km 438 x (1 - 0.99629 x 0.99) = 5.99 h/yr. Mutant: mainland never fails.
- A cable of 3 MW that never fails leaves 2 MW short: hours stay 438, only the energy falls to two fifths (2,190 to 876 MWh a year). Mutant: any cable counts as full supply.
- Off: all nine templates byte-identical.
- On, length empty: not offered, the page says so.

## Templates (ALL-TEMPLATES-1)

| Template | Expected here |
|---|---|
| Microgrid, single and staged | works when switched on; the 20 MW link's rating is proposed |
| The other seven | does not apply: the site has a grid |
