# Lines and cables of 110 to 132 kV: sources and a proposed range

**Status, 23 December 2026: decided by GK A2.** Rule: the five steps in [other-lines.md](other-lines.md). Data only, no template uses it yet. Everything is per km of route and year.

## Values

| Line | Normal, a year x hours | Bad end, a year x hours | h/yr per km |
|---|---|---|---|
| Overhead line, one circuit | 0.00218 x 3.21 | 0.0019 x 91.24 | 0.007 to **0.17** |
| Cable on land, one circuit | 0.00503 x 77.32 | 0.0093 x 101.13 | 0.39 to **0.94** |
| Cable under water, one circuit | 0.00503 x 77.32 | 0.0174 x 374.43 | 0.39 to **6.5** |
| Double overhead line, one cause takes both circuits | 0.00056 x 5.05 | 0.00089 x 32.9 | 0.003 to **0.03** |

Examples at the bad end: 5 km of overhead line 0.9 h/yr, 5 km of cable on land 4.7 h/yr, 5 km of double overhead line 0.15 h/yr.

## Overhead line, one circuit

| Source | Counted | A year per km | Hours each | h/yr per km |
|---|---|---|---|---|
| Norway 132 kV, 1996 to 2005 [1], tables 3.1.1 (p. 19) and 3.4.1 (p. 29), lasting faults | 187 | 0.0019 | 91.24 | **0.17** |
| Norway 33 to 110 kV, the same | 374 | 0.0045 | 16.42 | 0.07 |
| Germany 110 kV, earthed through a low resistance, 2004 to 2011 [2], p. 38 | 540 | 0.00599 | 3.19 | 0.019 |
| the same, 1994 to 2001 | 426 | 0.00789 | 2.74 | 0.022 |
| Germany 110 kV, earthed through a coil, 2004 to 2011 [2], p. 36 | 819 | 0.00218 | 3.21 | 0.007 |

- Norway's average is made by a few very long repairs: half took under 12.3 h, one 3,052 h.
- Norway's faults that clear by themselves (0.93 per 100 km) are not in it; Germany leaves out successful automatic reclosing.
- Newer Norwegian rates, 2016 to 2025: 110 to 132 kV about 0.23 lasting faults per 100 km on average, about 0.43 in 2025, read from the chart ([3], p. 10). No hours, so they do not count. With 91.24 h, 2025 would be 0.39 h/yr per km.
- Not used: 1.29 to 2.83 faults per 100 km from Ukraine and Russia, seen only in summaries; "0.1 to 0.3" per 100 km as generally accepted in Britain, no count ([4], p. 20).

## Cable, one circuit

| Source | Counted | A year per km | Hours each | h/yr per km |
|---|---|---|---|---|
| Norway 132 kV, 1996 to 2005 [1], tables 3.1.2 (p. 19) and 3.4.2 (p. 29), lasting faults | 30 | 0.0174 | 374.43 | **6.5** |
| Norway 33 to 110 kV, the same | 57 | 0.0093 | 101.13 | 0.94 |
| Germany 110 kV, low resistance, 2004 to 2011 [2], p. 38 | 81 | 0.00503 | 77.32 | 0.39 |
| the same, 1994 to 2001 | 104 | 0.00657 | 68.22 | 0.45 |
| Germany 110 kV, coil, 2004 to 2011 [2], p. 36 | 17 | 0.00140 | 39.58 | 0.06 |
| the same, 1994 to 2001 | 44 | 0.00432 | 66.09 | 0.29 |
| Britain, 132 kV plastic cable, 2006 to 2015 [4], p. 40; hours from another survey of 110 to 219 kV | not given | 0.00108 | 814 (33.9 days) | 0.88 |

- Norway's 132 kV network had only about 200 km of cable; the report does not say how much of it lies under water, where repairs take longest. Joints and terminations are in its count.
- Newer Norwegian rates, 2016 to 2025: 110 to 132 kV 0.57 faults per 100 km on average, 0.85 in the worst year (2019) ([3], p. 11). No hours. With 374 h: 2.1 to 3.2 h/yr per km.

## Double line, one cause takes both circuits

| Source | Counted | A year per km | Hours each | h/yr per km |
|---|---|---|---|---|
| Germany 110 kV, coil, 2004 to 2011 [2], p. 37 | 94 | 0.00056 | 5.05 | 0.0028 |
| the same, 1994 to 2001 | 164 | 0.00087 | 3.33 | 0.0029 |
| Germany 110 kV, low resistance, 2004 to 2011 [2], p. 38 | 17 | 0.00041 | 2.81 | 0.0012 |
| the same, 1994 to 2001 | 32 | 0.00135 | 2.19 | 0.0030 |
| North America, 200 to 299 kV, 2008 to 2014 [5], table I, p. 4 | not given | 0.00089 (0.1426 per 100 miles) | 32.9 | **0.029** |
| Western US and Canada, the same, table II | not given | 0.00096 (0.1537 per 100 miles) | 19.0 | 0.018 |

- North America counts per mile of all circuits, also of those without a second one on the tower, so the true rate of a double line can be higher. It also counts a circuit that went out together with something other than its neighbour, which works the other way.
- Germany's highest rate x longest hours is 0.0068.
- The long repairs in Norway are probably fallen towers and cut trees, which can take both circuits. The report does not say so, so they are not counted here.
- Both circuits failing for reasons of their own adds almost nothing over a few km.
- **Two cables in one trench:** no count found, so a goal cannot be called reached with that layout. Separate routes solve it.
- The check "at least 10 events": 0.1426 per 100 miles over 7 years gives 10 events from 1,000 miles of circuit on. The paper does not give the miles of the class, so the figure counts as step 2, marked so.

## Two transformers side by side

Counted in the same North American paper: 0.04 to 1.5 h/yr. See [grid-connection.md](grid-connection.md).

## GK A2's answers

1. **Cable:** a cable on land takes Norway's 33 to 110 kV class, which contains 110 kV; the note names the 6.5. A cable under water takes 6.5, the only figure that may include one.
2. **Events not given:** the figure is usable when fleet x years x rate gives 10 events; without the fleet it is step 2 and marked so.
3. **Voltage:** the nearest class counts where a source splits by voltage; a source that does not split is taken whole.

## Sources

1. Statnett, "Driftsforstyrrelser i 33-420 kV nettet, Årsstatistikk 2005", https://www.statnett.no/globalassets/for-aktorer-i-kraftsystemet/systemansvaret/leveringskvalitet/arsstatistikk-2005_-inneholder-en-del-informasjon-som-ikke-er-viderefort-i-senere-arsstatistikker.pdf
2. Vennegeerts, Schröders, Holthausen, Quadflieg, Moser, "Ermittlung von Eingangsdaten zur Zuverlässigkeitsberechnung aus der FNN-Störungsstatistik", 2013, https://www.vde.com/resource/blob/1650568/41ebfe7535ea27fb916ecd41b542a98c/vde-fnn-fgh-iaew-studie-eingangsdaten-zuverlaessigkeitsberechung-2013-data.pdf. Pages counted in the PDF.
3. Statnett, "Årsstatistikk 2025, Driftsforstyrrelser og feil i 33-420 kV-nettet", statnett.no. Slides counted in the PDF.
4. DNV, report 00391182-R-01-F, 132 kV overhead and underground, https://greengencymru.com/wp-content/uploads/DNV-Undergrounding-132kV-Assessment-Report.pdf
5. M. Papic and others, IEEE working group PACME, "Research on Common-Mode and Dependent (CMD) Outage Events in Power Systems - A Review", https://www.egr.msu.edu/~mitraj/research/pubs/jour/papic-mitra-etal_PACME-TF.pdf
