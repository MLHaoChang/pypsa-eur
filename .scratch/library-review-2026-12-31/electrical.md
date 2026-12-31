# Library review: electrical (31 December 2026)

Scope: `gridspine/templates/data/campus_assets.yaml` (93 assets), the class rule in `gridspine/producers/campus.py`, the defaults pack copy, and prices above 40 MVA. Rows: `electrical.tsv` (52 rows: 23 fine, 17 missing, 5 two values, 4 outdated, 2 wrong, 1 unmarked).

## The ten findings that matter most

1. **Prices above 40 MVA exist in the source the library already uses.** Ei's list (same file, same sheet) prices 52/12-24 kV to 63 MVA, 123-145/12-24 kV to 120 MVA, 123-145/36-52 kV to 200 MVA, 245/36-52 kV to 100 MVA, 245/123-145 kV to 315 MVA and 420/123-145 kV to 750 MVA. Converted as today (x0.10378): 33/11 kV 63 MVA 1,281,400 EUR; 110-132/33 kV 80 / 100 / 125 / 160 / 200 MVA 1,879,900 / 2,201,300 / 2,461,000 / 2,793,500 / 3,385,800 EUR. Same row families as today's prices, so there is no jump at 40 MVA (1,034,500 and 1,453,600 EUR). Effect: removes the stop for 30 to 100 MW sites.
2. **A substation is priced as transformers plus bays only.** Ei prices the rest separately: station base 343,900 to 524,700 EUR, building 496,800 EUR, neutral equipment 184,300 EUR per transformer (the transformer rows say "Exkl nollpunktutrustning"), fire wall 153,500 EUR per transformer, DC supply and station control. For 2 x 40 MVA at 132/33 kV that is +1.59 MEUR, 55 % on top of the two transformers. With it the total comes near ACER's 65.9 kEUR/MVA for a new air-insulated substation.
3. **32 of 41 transformers lose more than EU law allows for a new unit.** The class rule (1 kW/MVA no-load, 0.35 to 1.2 % load loss) gives a Peak Efficiency Index of 99.43 to 99.63 % where Regulation 548/2014 Tier 2 asks 99.53 to 99.77 %; the five 20/0.4 kV units exceed the Table I.1 maxima by up to 59 % (no-load) and 64 % (load). Only the four small 110/33 kV misses are stated in the file. Effect: transformer losses about 1.5 times too high, roughly 0.15 to 0.2 % of the energy through each stage, about 0.5 % of site energy over three stages (near 2 GWh a year at 50 MW).
4. **No change of price over the years, and no low or high.** DEA v0008 gives both: unchanged to 2030, then falling in a line to 2050, to 0.67 of the 2025 price for transformers (Table 9) and 0.83 for lines, cables, substations and compensation (Tables 3, 5, 7, 12); range plus or minus 30 %. Effect: a 2040 stage is 8 to 17 % cheaper than today's library says, a 2050 stage 17 to 33 %.
5. **No 110 kV cable, no overhead line, no 220 or 400 kV bay.** Ei has them: 123 kV cable 350,500 to 450,100 EUR/km (500 to 1200 mm2), line 216,000 (wood) to 519,500 EUR/km (steel, twin), 245 kV line bay 716,300 EUR, 420 kV 876,400 EUR. ACER 2026 medians are higher: 0.68 MEUR/km cable and 0.69 MEUR/km line at 110-150 kV. Use Ei as value and low, ACER as high.
6. **Cable prices are for rural ground.** The same 24 kV 3x240 cable costs 62,900 EUR/km rural, 126,200 urban, 170,500 city in Ei. A data centre, port or industrial plant is built-up ground: cable cost can be 2 to 2.7 times the library's.
7. **Cable current ratings are 12 to 15 % below the app's own PyPSA standard types** (20 kV: 0.22 / 0.28 / 0.36 kA against 0.252 / 0.319 / 0.421) and their basis is not stated (known, LG-05 G05-2). With three runs at most and 400 mm2 as the largest size, a 20 kV feeder ends below 48 MVA before any derating. Ei prices 630 mm2 at 12, 24 and 36 kV (108,600 / 121,300 / 199,200 EUR/km).
8. **33 kV cable costs 1.9 to 2.4 times 20 kV cable per km, mostly from scope.** Ei's 36 kV rows include joints, trench, traffic measures, earth wire and signal cable; its 12-24 kV rows do not. The file does not say so. A template that picks 33 kV pays for a scope the 20 kV one gets free.
9. **STATCOM and reactor notes say "no source found"; newer sources exist.** NEP 2023 prices a 30 kV reactor at 15 kEUR/Mvar; DEA v0008 Table 12 gives reactor 25 (19-33) and STATCOM 155 (119-202) kEUR/Mvar for 2025. The library's 20 Mvar STATCOM at 75 kEUR/Mvar is below DEA's low: possibly half the real price (low confidence, DEA's figure is for 380 kV, 100 Mvar).
10. **Transformer impedance has three values for one class.** 110/20 kV, 25 to 63 MVA: 8 / 10 / 11 % (class rule), 11.2 % (PyPSA types), 10 to 12.5 % (IEEMA rows of the 110/33 kV units). Fault current behind the transformer moves 20 to 25 % with it, which decides the switchgear class.

## What was checked

- **Prices: all 93.** Every Ei code and SEK figure named in a note (94 cells) was read from the xlsx and matches; sums, interpolations and the EUR rounding recomputed. No wrong price found.
- **Conversion.** ECB 2022 rate 10.6296 and Eurostat C27.1 index 108.6 to 119.8 read from the two APIs: both hold. A Swedish-index route gives +0.4 %, the wider C27 index -1.8 %.
- **Upkeep and life: 186 values, three passages.** DEA v0008 Table 13 (1.5 %), DEA v0006 notes L, Q (0.51 %) and C (40 a): all hold.
- **Notes' side figures.** NEP 2021 reactor 21 and STATCOM 130 kEUR/Mvar; OPTCL item 32 (35/30 and 260/200 kW); IEEMA p. 11 (7 rows, file hash matches): all hold.
- **Losses of all 41 transformers** against Regulation 548/2014 Table I.1 and Table I.7 (2019/1783).
- **Defaults pack 2026-12-25:** 279 of 279 rows equal the library.
- **Level check.** 220/110 kV 200 MVA: 4.84 MEUR here, 4.18 to 5.22 MEUR in DEA v0008 for 2025 (its Tables 8 and 9 disagree).
- **Top five findings read a second time** at the source (xlsx cells, both EU tables, DEA Table 9, PyPSA files, NEP 2023, ACER Annex I).

## What was not checked, and why

- IEC 60228, 60076-5, 62271-1, 60502-2: paid, not opened (known in LG-05).
- STATCOM losses 1.2 %, upkeep 3 %, lives 20 / 25 / 30 a, capacitor steps, the kA uplift of switchgear: no open source found.
- The three power-law extrapolations (2.5 MVA 33/11 kV; 1.6 and 2.5 MVA 20/0.4 kV): fit not recomputed.
- ACER 2026's price year and asset sizes: not stated in the table read. IEA's page returned 403; its "+75 % since 2019" for power transformers is quoted from ACER 2026, which cites it.
- Which template uses which entry: traced only for the data centre (132/33, 33/11 kV) and the concentrator (110/33 kV), from earlier notes.
- Whether Ei's 2022 values, raised 10 % by the index, match 2025 market prices. ACER 2026 reports costs rising more than 6 % a year above inflation since 2018. Only the one DEA cross-check supports the level.
- TR_33_11_2p5 against Table I.1 with its 36 kV correction factors.

## What to add to the library

1. Transformers: TR_33_11_50, _63; TR_110_33_80 to _200; TR_132_33_125 to _200; TR_110_20_80, _100; TR_220_33_40 to _100; TR_400_110_200 to _300 (prices in the TSV; losses for 100 MVA and more at 110-132/33 kV not found, use the Tier 2 minimum, marked assumed).
2. Bays by kind: transformer bay, line bay, bus coupler, air or gas insulated, at 110-132, 220 and 400 kV.
3. A `substation works` kind: station base, building, neutral equipment, fire and noise walls, DC supply, station control.
4. Cables at 110-132 and 220 kV and 630 mm2 at 11 to 33 kV; overhead lines at 110-132 and 220 kV; cable ends.
5. Three fields on every price: low, high, and a factor by build year (DEA v0008).
6. A ground class for cables (rural, urban, city) and a stated scope per row.
7. Losses that meet Tier 2 for every transformer, or a mark "below EU minimum" where a value is kept.
8. One impedance per class, with its source, in place of the three.
9. The laying basis of every cable rating.
10. A filter entry that points to the pack's price; compensation at 110 kV and above 20 Mvar.

Sources opened: Ei Normvärdeslista 2024-2027 (xlsx), DEA Technology Data for Energy Transport v0006 and v0008, ACER UIC 2026, NEP 2021 and 2023 cost sheets, Regulations (EU) 548/2014 and 2019/1783, IEEMA manual ch. 1, OPTCL specification, PyPSA standard types, ECB and Eurostat APIs. Links are in the TSV.
