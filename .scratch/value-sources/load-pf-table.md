# Load power factor: the nine templates and the published ranges (LOAD-PF-1)

22 December 2026. For the owner's choice. Nothing in the app changes until then.

## What the table shows

- With the app's default grid code, the reactive power check of the drafted site goes from pass to fail on three templates at 0.95 (data centre, data centre staged, ammonia staged). With the study's measures all nine pass at both values.
- With the default grid code nothing more is bought at 0.95: same transformers, no Mvar, same cost. The site's own inverters give the missing Mvar; on the staged data centre the new transformers are enough.
- The value costs money only when the limit is tighter. Then 0.95 buys 5 to 15 Mvar more than 0.98 on two or three templates, for at most €0.14 million each.
- At 0.95 with the assumed generic range, both data centre templates also fail the voltage inside the campus, even with the measures. That band (0.95 to 1.05) is itself an assumption.
- **0.95 is not the cautious value for an electrolyser whose thyristor rectifier has no filters.** Such a rectifier is at 0.82 even at full load, more than twice the Mvar of 0.95. With the electrolysers at 0.82 (one simulated design) and all other loads at 0.95, all three hydrogen and ammonia templates fail as drafted under the default grid code. They still pass with measures at the same cost, but only on Mvar from the site's inverters:

  | Template | Highest Mvar, at 0.95 → at 0.82 | Limit, Mvar | As drafted, at 0.95 → at 0.82 | Mvar from the inverters, at 0.95 → at 0.82 |
  |---|---|---|---|---|
  | Hydrogen hub | 34.0 → 57.2 | 15.5 | fail → fail | 18.3 → 40.4 |
  | Hydrogen hub, staged | 31.8 → 49.3 | 39.6 | pass → fail | 0.0 → 13.6 |
  | Ammonia, staged | 36.6 → 59.4 | 27.9 | fail → fail | 8.9 → 30.6 |

- The hydrogen hub fails as drafted at both values, under every limit.

## What the sources say

"Read" means the document itself was opened and searched.

| Load | Published | Source |
|---|---|---|
| Data centre, modern supplies | Power electronics run at "roughly unity"; filters can make the site leading. Modern UPS inputs "often achieve ≥0.99" (a manufacturer) | [NERC white paper, July 2025](https://www.nerc.com/globalassets/who-we-are/standing-committees/rstc/whitepaper-characteristics-and-risks-of-emerging-large-loads.pdf), read; [Fuji Electric](https://americas.fujielectric.com/the-importance-of-power-factor-in-data-center-ups-selection/), read |
| Data centre, server supplies | At least 0.95 for the 80 PLUS 230 V class | [Bel Fuse](https://www.belfuse.com/resource-library/blog/ruby-efficiency-what-the-new-80-plus-tier-means-for-front-end-power-supplies-and-data-centers), **search result only**, the page refused to open |
| Mineral plants | 0.75 to 0.85 at the connection without compensation. Built plants aim for 0.95 at 220 kV; one on an island network for 0.85 to 0.90 | [Ahrens and Konstantinovic, ABB, SME 2007](https://library.e.abb.com/public/0a044a04d0edef2fc12572d4002607f8/SME_07-025_13.pdf), read |
| Motors and industry | Induction motors 0.30 to 0.90 depending on load; industry about 0.8 uncorrected; chemical plants 0.65 to 0.75; 0.95 is the usual corrected value | [Eskom fact sheet](https://www.eskom.co.za/eas/wp-content/uploads/2021/05/POWER-FACTOR-TECHNICAL-OVERVIEW.pdf), read; [US DOE fact sheet](https://www.energy.gov/sites/prod/files/2014/04/f15/mc60405.pdf), read (fees below 0.95) |
| Electrolyser, thyristor rectifier | Simulated 1 MW, 12-pulse, bare: 0.82 at full load, 0.62 at 60 %, 0.35 at 20 %. With trap filters: 0.99 at full load, 0.92 at 20 %. A gigawatt-scale study assumes 0.86 | [Aalborg thesis 2022](https://projekter.aau.dk/projekter/files/474444653/Thesis___MW_Level_Power_Converter_Solutions_for_Power_to_X_Application.pdf), tables 16 and 17, read; [Chalmers thesis 2024](https://odr.chalmers.se/bitstreams/43c3aad7-7977-439a-95c3-c68cef85b318/download), read |
| Large industrial rectifier (not an electrolyser) | At least 0.98, reached with a filter and a STATCOM (simulated) | [Solanki et al., PCIM 2013](https://ei.uni-paderborn.de/fileadmin/elektrotechnik/fg/lea/Forschung/Publikationen/2013/189_Solanki.pdf), read |
| Electrolyser, IGBT rectifier | Can hold 1.0. Simulated 1 MW active front end: 0.99 down to 60 % load, 0.95 at 40 %, 0.75 at 20 % | [arXiv 2503.17092](https://arxiv.org/pdf/2503.17092), read; Aalborg thesis, table 51 |
| What grids ask of large loads | 0.95 lagging to 0.95 leading (Ameren); 0.97 lagging to 0.99 leading (CAISO) | [CIGRE US paper, arXiv 2601.12686](https://arxiv.org/pdf/2601.12686), read; the utilities' own documents were not |

- No measured power factor of a running data centre was found, and only simulated values for electrolysers.
- 0.98 fits data centre supplies. For motors it is above every range found. An electrolyser reaches it only with an IGBT rectifier or with filters.
- **One fixed power factor is a poor model of an electrolyser with a bare thyristor rectifier.** Its Mvar stay high as the load falls, and neither 0.95 nor 0.98 shows that. At full load, too, 0.95 gives less than half of its Mvar. Such a site needs its own typed value.
- 0.95 is the corrected value plants aim for and grids ask for, not what bare motors draw (about 0.8).

## The choice

1. **By load kind (recommended):** 0.98 for IT load, 0.95 for all other loads. This follows the sources. With the default grid code it changes one drafted verdict (ammonia staged) and no cost. Each electrolyser row then says: "A thyristor rectifier without filters draws more reactive power than this, above all at part load. Enter its own power factor."
2. **0.95 for every load:** the simplest value, and cautious for most loads but not for an electrolyser without filters. It changes three drafted verdicts, and for data centres it is more cautious than the sources suggest.
3. **0.98 for every load (as today):** nothing changes. For motors it is above every range found.

In all three the user can change the value on each load, and it is marked as an assumption with its source.

## How it was calculated

- Each template was solved once with the app's own solve, its own settings and its island file, then drafted, sized and equipped by the campus study at each value. All 69 runs finished (six per template, six by kind, nine with the electrolysers at 0.82), and every hour of the reactive power sizing converged.
- Engine code: `claude/value-sources-1a` at 45cb79dd. Four of the nine have one planning period, the others several; purchases are summed over all.
- "By kind" was run only for the two data centre templates. On the others no load is IT load, so it equals their 0.95 row.
- "As it is" is the drafted site. "With measures" is after the study has set the inverters and bought equipment. The inverters' Mvar cost nothing here and rest on their own assumed ratings, so part of the difference is hidden there.
- **The typed limit is an example.** No template comes with one. 0.97 is CAISO's lagging limit as the CIGRE paper gives it, used on both sides, with the EU code for everything else. A typed 0.95, such as Ameren's, gives the same Mvar limit as table 2; the generic voltage bands of table 2 would not apply.
- The transformer, switchgear, cable and campus voltage limits are assumed in all three tables; only the reactive limit changes source.
- Leading power factor was not run. GK GridSpine's unity case is still to come with PR 2.
- The IPP hybrid has no load. Its cable loading fails at both values, which has nothing to do with this question. The coordinator's explanation: one connection is drawn as two, so half of the export flows through the import cable; #3120 and a follow-up correct it.

#### Table 1. EU code range, 48 % of the peak exchange (the app's default). Limit from: grid code

| Template | Load pf | Highest Mvar at the connection | Limit, Mvar | Reactive power: as it is → with measures | Mvar the inverters give | Mvar bought | Transformers bought, MVA | Cost of all measures, €M | Other checks that fail |
|---|---|---|---|---|---|---|---|---|---|
| Data centre | 0.98 | 16.8 | 19.2 | pass → pass | 0.0 | 0 | 1 × 63, 3 × 25 | 6.80 | - |
| Data centre | 0.95 | 24.3 | 19.2 | fail → pass | 3.3 | 0 | 1 × 63, 3 × 25 | 6.80 | - |
| Data centre | by kind | 18.8 | 19.2 | pass → pass | 0.0 | 0 | 1 × 63, 3 × 25 | 6.80 | - |
| Data centre, staged | 0.98 | 17.6 | 23.9 | pass → pass | 0.0 | 0 | 1 × 80, 3 × 25 | 7.22 | - |
| Data centre, staged | 0.95 | 24.9 | 23.9 | fail → pass | 0.0 | 0 | 1 × 80, 3 × 25 | 7.22 | - |
| Data centre, staged | by kind | 19.6 | 23.9 | pass → pass | 0.0 | 0 | 1 × 80, 3 × 25 | 7.22 | - |
| Hydrogen hub | 0.98 | 20.9 | 15.5 | fail → pass | 5.5 | 0 | 1 × 125 | 6.70 | - |
| Hydrogen hub | 0.95 | 34.0 | 15.5 | fail → pass | 18.3 | 0 | 1 × 125 | 6.70 | - |
| Hydrogen hub, staged | 0.98 | 20.9 | 39.6 | pass → pass | 0.0 | 0 | 1 × 125 | 8.07 | - |
| Hydrogen hub, staged | 0.95 | 31.8 | 39.6 | pass → pass | 0.0 | 0 | 1 × 125 | 8.07 | - |
| Ammonia, staged | 0.98 | 22.4 | 27.9 | pass → pass | 0.0 | 0 | 1 × 125 | 6.70 | - |
| Ammonia, staged | 0.95 | 36.6 | 27.9 | fail → pass | 8.9 | 0 | 1 × 125 | 6.70 | - |
| Microgrid | 0.98 | 1.3 | 9.6 | pass → pass | 0.0 | 0 | none | 0.62 | - |
| Microgrid | 0.95 | 2.1 | 9.6 | pass → pass | 0.0 | 0 | none | 0.62 | - |
| Microgrid, staged | 0.98 | 2.5 | 9.6 | pass → pass | 0.0 | 0 | none | 0.82 | - |
| Microgrid, staged | 0.95 | 4.0 | 9.6 | pass → pass | 0.0 | 0 | none | 0.82 | - |
| Concentrator, staged | 0.98 | 10.2 | 16.8 | pass → pass | 0.0 | 0 | none | 1.52 | - |
| Concentrator, staged | 0.95 | 14.7 | 16.8 | pass → pass | 0.0 | 0 | none | 1.52 | - |
| IPP hybrid (no load) | 0.98 | 0.0 | 33.6 | pass → pass | 0.0 | 0 | none | 2.75 | cable loading: fail → fail (assumed limit) |
| IPP hybrid (no load) | 0.95 | 0.0 | 33.6 | pass → pass | 0.0 | 0 | none | 2.75 | cable loading: fail → fail (assumed limit) |

#### Table 2. Generic range, power factor 0.95. Limit from: **assumed**

| Template | Load pf | Highest Mvar at the connection | Limit, Mvar | Reactive power: as it is → with measures | Mvar the inverters give | Mvar bought | Transformers bought, MVA | Cost of all measures, €M | Other checks that fail |
|---|---|---|---|---|---|---|---|---|---|
| Data centre | 0.98 | 16.8 | 13.2 | fail → pass | 2.2 | 0 | 1 × 63, 3 × 25 | 6.80 | - |
| Data centre | 0.95 | 24.3 | 13.2 | fail → pass | 8.9 | 10 | 1 × 63, 3 × 25 | 6.87 | campus voltage: fail → fail (assumed limit) |
| Data centre | by kind | 18.8 | 13.2 | fail → pass | 4.1 | 0 | 1 × 63, 3 × 25 | 6.80 | campus voltage: fail → pass (assumed limit) |
| Data centre, staged | 0.98 | 17.6 | 16.4 | fail → pass | 0.3 | 0 | 1 × 80, 3 × 25 | 7.22 | - |
| Data centre, staged | 0.95 | 24.9 | 16.4 | fail → pass | 4.0 | 10 | 1 × 80, 3 × 25 | 7.36 | campus voltage: fail → fail (assumed limit) |
| Data centre, staged | by kind | 19.6 | 16.4 | fail → pass | 2.2 | 5 | 1 × 80, 3 × 25 | 7.36 | - |
| Hydrogen hub | 0.98 | 20.9 | 10.7 | fail → pass | 10.2 | 0 | 1 × 125 | 6.70 | - |
| Hydrogen hub | 0.95 | 34.0 | 10.7 | fail → pass | 23.0 | 0 | 1 × 125 | 6.70 | - |
| Hydrogen hub, staged | 0.98 | 20.9 | 27.1 | pass → pass | 0.0 | 0 | 1 × 125 | 8.07 | - |
| Hydrogen hub, staged | 0.95 | 31.8 | 27.1 | fail → pass | 8.5 | 0 | 1 × 125 | 8.07 | - |
| Ammonia, staged | 0.98 | 22.4 | 19.1 | fail → pass | 3.5 | 0 | 1 × 125 | 6.70 | - |
| Ammonia, staged | 0.95 | 36.6 | 19.1 | fail → pass | 17.2 | 0 | 1 × 125 | 6.70 | - |
| Microgrid | 0.98 | 1.3 | 6.6 | pass → pass | 0.0 | 0 | none | 0.62 | - |
| Microgrid | 0.95 | 2.1 | 6.6 | pass → pass | 0.0 | 0 | none | 0.62 | - |
| Microgrid, staged | 0.98 | 2.5 | 6.6 | pass → pass | 0.0 | 0 | none | 0.82 | - |
| Microgrid, staged | 0.95 | 4.0 | 6.6 | pass → pass | 0.0 | 0 | none | 0.82 | - |
| Concentrator, staged | 0.98 | 10.2 | 11.5 | pass → pass | 0.0 | 0 | none | 1.52 | - |
| Concentrator, staged | 0.95 | 14.7 | 11.5 | fail → pass | 3.0 | 0 | none | 1.52 | - |
| IPP hybrid (no load) | 0.98 | 0.0 | 23.0 | pass → pass | 0.0 | 0 | none | 2.75 | cable loading: fail → fail (assumed limit) |
| IPP hybrid (no load) | 0.95 | 0.0 | 23.0 | pass → pass | 0.0 | 0 | none | 2.75 | cable loading: fail → fail (assumed limit) |

#### Table 3. A typed limit, power factor 0.97. Limit from: entered (an example, see below)

| Template | Load pf | Highest Mvar at the connection | Limit, Mvar | Reactive power: as it is → with measures | Mvar the inverters give | Mvar bought | Transformers bought, MVA | Cost of all measures, €M | Other checks that fail |
|---|---|---|---|---|---|---|---|---|---|
| Data centre | 0.98 | 16.8 | 10.0 | fail → pass | 5.2 | 0 | 1 × 63, 3 × 25 | 6.80 | - |
| Data centre | 0.95 | 24.3 | 10.0 | fail → pass | 11.9 | 5 | 1 × 63, 3 × 25 | 6.94 | - |
| Data centre | by kind | 18.8 | 10.0 | fail → pass | 7.1 | 0 | 1 × 63, 3 × 25 | 6.80 | - |
| Data centre, staged | 0.98 | 17.6 | 12.5 | fail → pass | 4.0 | 5 | 1 × 80, 3 × 25 | 7.36 | - |
| Data centre, staged | 0.95 | 24.9 | 12.5 | fail → pass | 1.9 | 20 | 1 × 80, 3 × 25 | 7.44 | - |
| Data centre, staged | by kind | 19.6 | 12.5 | fail → pass | 3.5 | 5 | 1 × 80, 3 × 25 | 7.36 | - |
| Hydrogen hub | 0.98 | 20.9 | 8.1 | fail → pass | 12.7 | 0 | 1 × 125 | 6.70 | - |
| Hydrogen hub | 0.95 | 34.0 | 8.1 | fail → pass | 25.5 | 0 | 1 × 125 | 6.70 | - |
| Hydrogen hub, staged | 0.98 | 20.9 | 20.7 | fail → pass | 3.9 | 0 | 1 × 125 | 8.07 | - |
| Hydrogen hub, staged | 0.95 | 31.8 | 20.7 | fail → pass | 14.6 | 0 | 1 × 125 | 8.07 | - |
| Ammonia, staged | 0.98 | 22.4 | 14.6 | fail → pass | 7.9 | 0 | 1 × 125 | 6.70 | - |
| Ammonia, staged | 0.95 | 36.6 | 14.6 | fail → pass | 21.6 | 0 | 1 × 125 | 6.70 | - |
| Microgrid | 0.98 | 1.3 | 5.0 | pass → pass | 0.0 | 0 | none | 0.62 | - |
| Microgrid | 0.95 | 2.1 | 5.0 | pass → pass | 0.0 | 0 | none | 0.62 | - |
| Microgrid, staged | 0.98 | 2.5 | 5.0 | pass → pass | 0.0 | 0 | none | 0.82 | - |
| Microgrid, staged | 0.95 | 4.0 | 5.0 | pass → pass | 0.0 | 0 | none | 0.82 | - |
| Concentrator, staged | 0.98 | 10.2 | 8.8 | fail → pass | 1.3 | 0 | none | 1.52 | - |
| Concentrator, staged | 0.95 | 14.7 | 8.8 | fail → pass | 5.6 | 5 | none | 1.65 | - |
| IPP hybrid (no load) | 0.98 | 0.0 | 17.5 | pass → pass | 0.0 | 0 | none | 2.75 | cable loading: fail → fail (assumed limit) |
| IPP hybrid (no load) | 0.95 | 0.0 | 17.5 | pass → pass | 0.0 | 0 | none | 2.75 | cable loading: fail → fail (assumed limit) |
