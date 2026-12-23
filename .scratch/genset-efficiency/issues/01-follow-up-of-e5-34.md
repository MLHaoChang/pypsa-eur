# Follow-up of E5-34: the CO2 sentence for units without an efficiency

Status: ready-for-agent

From the reviews of #3275 (GK A2, UX). None of these blocked it.

1. **Which units are named** (first). The list of fuel names misses "genset", "engine", "CHP", "petcoke", "naphtha", "biomass" and names in other languages ("Erdgas", "Steinkohle", "Braunkohle"). Safer: name every generator whose carrier has CO2 above 0, except grid and import carriers and a supply on a fuel bus. `services/fuel_efficiency.py`.
2. **Heat units.** "Became electricity" is wrong for a unit on a heat bus.
3. **A CO2 limit must not read as kept** on a total that the sentence calls too low. The headline card of a CO2 limit says nothing yet either (`routers/results.py` `_co2_goal_headline`).
4. **Saved studies** of these templates with a CO2 figure need their out-of-date mark: a Rule in `services/adequacy/study_rules.py`, with #3177 or right after it.
5. **Still silent:** the CO2 figures of a single asset (`services/asset_results/compute.py`), and the study mix with its ranking (`services/study_chain/mix.py`).
6. **A test for `services/adequacy/front.py`:** nothing fails when it stops passing `efficiency_note` on; the test checks only the words.
7. Optional (UX): the empty efficiency field says "100 % assumed" in grey; "and solve again" in the results, if the total changes only after a new solve.
