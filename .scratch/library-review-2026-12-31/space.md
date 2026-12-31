# Space of one unit per kind: review (group `space`, 31 December 2026)

For task 06 (shape: space of one unit per kind) and ASSET-SPACE-1 / SITE-AREA-LIMIT-1.
Table: `space.tsv` (37 rows).
Read: `pypsa-gui/frontend/src/site3d/assetLibrary.ts`, `templates.ts`, `footprints.ts`, `fit.ts`, `backend/services/site_service.py` in wt-docs.

## State today

No size in `assetLibrary.ts` names a source, and none is marked assumed. Only the five data-centre kinds say "placeholder size".
The sizes exist once (no second copy in the backend or the templates), so there is no two-places conflict for the numbers themselves.
Already known (LG-04, closed at PR1): no maker dimension was admitted and "scaling body size by MW" was refused. This review does not reopen that. It checks land per MW or MWh against public catalogues, which LG-04 did not do.

Counts by kind: wrong 13, unmarked 11, missing 8, fine 2, two values 2, outdated 1.

## The ten findings that matter most

Effect = change in land the views and the area limit would count.

1. **Ground solar takes 2.5 to 3 times too much land.** Code: 2.5 ha per MW. Danish Energy Agency (data sheet of August 2026): 0.78 ha/MWp, 1.01 ha per MW AC in 2025, falling to 0.58 ha/MWp in 2050; range 0.49 to 0.97; tracker 1.12. Solar is the largest land user in most templates, so a site that fits is shown as not fitting. A 50 MW field: 125 ha today, about 50 ha right.
2. **Wind: the whole spacing rectangle counts as used land.** 10 turbines count 229 ha. The agency gives about 50 m × 50 m per turbine (2.5 ha for 10). With the area limit this would push every on-site turbine out of the design. Spacing and noise distance (600 to 800 m) need their own figure, apart from land taken.
3. **Above 120 units the land stops growing (code bug).** `unitGrid` and `tankArray` return the area of the drawn units and do not multiply by `each`; `turbineArray` does. A 1,000 MWh battery counts 2,700 m² instead of about 8,100; a 20,000 MWh hydrogen store 1.2 ha instead of about 10.5. Hits hydrogen and ammonia first.
4. **Heat pump far too small.** Code: one 20-foot box per 5 MW electric, 10 to 12 m² per MW. Agency: 110 m² per MW of heat for air source at 10 MW (50 to 150), 30 for waste heat or sea water (20 to 60), 20 to 30 for process heat pumps. Per MW electric that is 8 times (water source) to 25 to 80 times (air source) more than today.
5. **Battery land about 3 times too low.** Code layout gives 7 to 10 m²/MWh. 21 built lithium-ion plants measured from satellite images average 34 kWh/m² = 29 m²/MWh; the densest 62 kWh/m² = 16 m²/MWh (Reber et al. 2023). The container itself is fine (4 MWh in a 20-foot box is the agency's 2035 value; 3 MWh in 2025).
6. **Electrolyser 2 to 4 times too dense.** Code: 5 MW per 40-foot box; 50 m²/MW at 10 to 20 MW, 23 at 100 MW. Agency, PEM plant with safety distances, 2025: 200 m²/MW at 10 MW, 90 at 100 MW (32 to 160); 64 in 2030, 22.5 in 2050. Alkaline about double. Two makers put 2.5 MW, not 5, in a 40-foot box.
7. **Hot-water tank does not match its own capacity.** 12 m × 20 m is 2,262 m³ and holds about 130 MWh at 55 K, not 250 MWh. So the store shows half the tanks it needs. Agency table: 1.1 to 1.5 m²/MWh at 5,000 m³, 4 to 5 at 500 m³, and "several times" that in practice; code 0.6 to 0.9.
8. **Free space is drawn but not counted.** `fit.ts` adds up bare footprints: not the 8 m packing gap, not the 10 m around solar, not the 50 m around hydrogen tanks (one tank group: 600 m² counted, 15,600 m² kept free). ASSET-SPACE-1 point 2 asks for unit + free space.
9. **Gas turbine, flywheel, compressed air, fuel cell too small.** Gas turbine 12 m²/MW against 40 (5 to 40 MW units) or 20 (larger); flywheel 16 to 28 against about 200 m²/MW; compressed-air surface plant 10 against 40 to 125; fuel cell 2 MW per 20-foot box against 1.5 MW in a 40-foot plus a 20-foot box (one maker).
10. **Typed sizes cannot reach Load or Bus.** `FOOTPRINT_CLASSES` (frontend and backend alike) leaves out Load and Bus. The cooling plant and the switchgear building keep "placeholder size" for ever, and a data hall, the largest object of the data-centre template, cannot be changed. Task 06 moves these figures, so it should not copy this gap.

Smaller: roof solar 6,000 m²/MWp against 4,480 (no land, only roof fit). Transformer comment says "400 MVA ≈ 12 m", the formula gives 16.9 m. Data hall 800 m²/MW is in range only when cooling and backup yards are inside it (source: gross internal area 571 to 714 m²/MW plus 30 % outside), yet those are also drawn separately. The fallback "load" uses the data hall figure for any consumer. Pumped hydro 80 m²/MWh is true only at about 850 m head.

## Coming kinds

| Kind | Found | Source |
|---|---|---|
| Heat pump | 20 to 150 m² per MW heat by source and size; unit 1, 3, 10 MW heat | Danish Energy Agency, sheets 40 and industrial 2.a/2.b |
| Electric boiler | 20 to 40 m² per unit, 5 to 6.5 m high, plus 50 to 100 m² for heat exchangers; unit 5 or 20 MW | same catalogue, chapter 41 |
| Gas or oil boiler | 8 m²/MW (7 to 10); biomass 200 | industrial process heat sheet 6.1, 6.2 |
| Charger for trucks | bay at least 4.7 to 5.05 m × 19 m, 5 m clear height, exit road 9 to 13 m | CharIN site paper v1.0, July 2025 |
| Shore power | not found | one unopened figure (about 190 m²), rating unknown |
| E-methanol plant | about 4,000 m² for 300 t/day (69 MW), without electrolyser and carbon capture | agency, chapter 96 |
| Ammonia plant | 150 × 100 m for 1,390 t/day, without storage | agency, chapter 98 |
| Hydrogen tank | 500 kg at 200 bar in 12.3 × 2.4 × 2 m; system 40 to 50 m² | agency, chapter 151 table 3 |
| Tanks for liquids | not found (paid standards) | |

## What was checked, and how

- The 28 code rows of the table against the code's own arithmetic: land per MW or MWh at template sizes recomputed with the formulas of `templates.ts` (script `space_scripts/today.py`).
- Sources opened and read at the cell or sentence: four Danish Energy Agency data sheets and three catalogue texts (downloaded 31 December 2026 from ens.dk), Reber et al. 2023 (open copy), Tesla Megapack 2 XL data sheet rev. 1.5.1, CharIN site paper, New York 2020 fire code text, HDF FC1500 sheet, Accelera HyLYZER sheets, RICS article of July 2024.
- Second check of the top five: solar, heat pump, electrolyser and battery container read once in the spreadsheet cell and once in the catalogue text or by column position; battery land read in two text extractions of the paper; the 120-unit bug read in the code.
- Physics by hand, marked as own: tank volume to MWh, hydrogen mass to pressure, basin area to head.

## Not checked, and why

- Fire distances from the standards themselves: NFPA 855, NFPA 2, NFPA 37, EIGA Doc 15, IEC 61936-1 (transformers), tank spacing rules. All paid or blocked. The 3 ft and 10 ft battery distances come from the New York code text, a US rule; no European rule was found.
- Wind spacing in rotor diameters and MW per km²: nrel.gov is not reachable from this session; only a search summary was seen.
- Switchyard bay sizes, feeder bay, manifold, offtake, store cube, transformer body: no openable source found in the time.
- Heights (hall 12 m, turbine hall 20 m, stacks): not checked.
- Noise distances per kind: nothing found except wind.
- Accelera figures: the PDF text has garbled digits (reads "77 m x 73 m (227 m2)"); the values 17 m × 13 m (221 m²) come from the maker page as summarised by search. Low confidence.
- Kassø site area, shore power sizes, data hall figures from more than one author.
- Whether any saved project already relies on today's areas (task 06 says no figure changes in its own step; the corrections above belong to a later, separate change).

## What to add to the library

1. Per kind: unit width, length, height, capacity of one unit, free space, land per MW or MWh as a check, each with low, high, source and year, or "Assumed". The table gives a start for 20 kinds.
2. Year columns where the source has them (battery box, PEM plant, solar, turbine size).
3. Separate entries: air-source and water-source heat pump, process heat pump, electric boiler, fuel boiler; PEM and alkaline electrolyser; fixed and tracking solar; truck charging bay; methanol and ammonia plant.
4. Two area figures for wind: land taken and spacing.
5. The pressure of the hydrogen tank and the temperature difference of the heat tank as stated inputs, since they set the capacity of one unit.
6. A mark on every fire or safety distance saying which rule it follows and for which country; today all four are placeholders.
