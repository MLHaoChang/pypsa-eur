# Grid connection: sources and a proposed bad end

**Status, 23 December 2026: decided by GK A2.** Issue 30, point 9. Rule: the five steps in [other-lines.md](other-lines.md). The user can change every value.

What the row means (OUTAGE-DATA-4): one 110 kV breaker and one transformer above 10 MVA without a spare on site. The line or cable is not counted.

## Values

| Part | Normal, a year x hours | Bad end, a year x hours | h/yr, normal to bad |
|---|---|---|---|
| Transformer, no spare stated | 1/65 x 1,178.5 | 0.0283 x 3,311 (1.07 % of the hours) | 18.1 to **93.7** |
| Breaker, 110 kV | 1/48 x 15 | 1/24 x 95 | 0.3 to **4.0** |
| Both | 0.0362 x 509.2 | 0.0700 x 1,396 | 18.4 to **97.7** |
| Transformer, spare or delivery time stated by the user | | 0.0283 x the stated hours | for 192 h: 5.4 |

The user enters or confirms the time; 192 h may be shown as an example, marked as an estimate.

A connection without a transformer (the hybrid plant, 110 kV on both sides) has the breaker's line alone: 0.3 to 4.0 h/yr.

**Known before this was written:** issue 30 says that at twice today's value the data centre's best design comes to about 2.8 of its 3 hours. The first proposal, 34.6 h/yr, was 1.9 times today's value; 97.7 is 5.3 times. The choice was therefore GK A2's.

## Transformer

**Step 1, sources with counted failures and hours, or a share of hours out over a year:**

| Source | Machines | Counted | Failures a year | Hours each | h/yr |
|---|---|---|---|---|---|
| NERC, State of Reliability 2026 [1], figure 4.17, p. 67 | North America, 200 kV and above, 2025 | whole fleet | not given | not given | **30.7** (0.35 %) |
| the same, automatic trips only | the same | whole fleet | not given | not given | 14.0 (0.16 %) |
| NERC, reports of 2013, 2016 and 2017 (next section) | the same, 2012, the worst year that more than one report gives | whole fleet | not given | not given | **93.7** (1.07 %) |
| IEEE 1979 [2], table 3, p. 7 (today's value) | above 10 MVA, industry | about 100 in the survey; the interval of this row fits 2 to 10 | 1/65 | 1,178.5, an estimate for work around the clock | 18.1 |
| IEEE 1972 [2], table 2, p. 7 | above 15 kV, industry | interval fits 13 to 34 | 1/77 | 1,076, actual down time | 14.0 |
| Norway 1996-2005 [3], tables 3.1.3 (p. 20) and 3.4.3 (p. 30) | 220 to 300 kV | 29 | 0.0122 | 1,000 | 12.2 |
| the same | 132 kV | 22 | 0.0036 | 368 | 1.3 |
| the same | 33 to 110 kV | 59 | 0.0057 | 31 | 0.2 |
| Germany 2004-2011 [4], pp. 36 to 39 | 220 kV | 90 | 0.0283 | 30 | 0.9 |
| the same | 110 kV, two kinds of earthing | 260 and 139 | 0.0088 and 0.0148 | 16 and 28 | 0.1 and 0.4 |

Norway counts lasting faults only and leaves voluntary waiting out of the repair time. Germany counts every outage, also the short ones.

**Rate without hours:** CIGRE 1978, substation transformers 100 to 300 kV, one failure in 45 years, more than 1,000 failures in the survey ([2], table 4, p. 9).

**From share to pair:** NERC gives no rate. The rate is the highest counted one, 0.0283 a year (Germany, 220 kV, 90 outages), and the hours are those that give the share: 93.7 / 0.0283 = 3,311 h. Pairing the share with 1,178.5 h would mean one failure in 13 years, which no count supports. Long outages are also the stricter reading where a store or fuel bridges the first hours.

**By voltage:** below 200 kV the counted hours are far lower, 0.1 to 1.3 h/yr. Networks there usually have a second transformer or a spare, which this row does not have. So a lower bad end for 110 kV is not proposed.

### Which NERC figure holds for the years before 2015

Transformers at 200 kV and above, automatic trips + switched off by hand without a plan, % of the year:

| Report | 2011 | 2012 | 2013 | 2014 |
|---|---|---|---|---|
| 2013, figure 1.2, p. 11 | 0.26 + 0.30 | 0.50 + 0.58 | | |
| 2014, figure 1.3, p. 13 | 0.07 + 0.24 | 0.04 + 0.26 | 0.10 + 0.36 | |
| 2016, figure 4.23, p. 48 | 0.78 + 0.43 | 0.49 + 0.58 | 0.39 + 0.65 | 0.41 + 0.28 |
| 2017, figure 4.16, p. 42 | | 0.49 + 0.58 | 0.39 + 0.65 | 0.41 + 0.28 |
| 2018, figure 3.17, p. 33 | | | 0.39 + 0.65 | 0.41 + 0.28 |

- The 2014 report stands alone. Three reports agree on 2012 (1.07 to 1.08 %) and three on 2013 (1.04 %). The largest year that a second report confirms is **2012, 1.07 %, 93.7 h/yr**.
- 2011 stays unconfirmed: 0.56, 0.31 and 1.21 %. It is not counted; 1.21 % would be 106 h/yr.
- From 2015 on the figures are 0.21 to 0.35 %. NERC names a large change of the counted transformers in 2015 and does not call the older figures wrong. The 2015 report has no such figure.
- Without the outages switched by hand, 2012 is 0.49 %, 43 h/yr.

### Not used, and why

- **Australia, 12 months without a spare** (Victoria 2025 [5], table 4, p. 44): 1 % a year x 12 months = 88 h/yr. The 1 % is "based on historic data", the 12 months are a planning assumption. The market operator assumes 24 months for one station [6]. Neither is counted.
- **AIEE 1959, above 15 kV** ([2], p. 6): 1/50 x 2,000 h = 40 h/yr. Its interval fits 2 to 8 failures.

## Breaker, 110 kV

| Source | Counted | Failures a year | Hours each | h/yr |
|---|---|---|---|---|
| CIGRE 1974-77, 100 to 200 kV ([2], tables 15 and 16, pp. 24 and 25) | intervals fit more than 100 each | 1/24 (minor), 1/60 (major) | 20 (minor), 95 (major) | highest x longest **4.0**; both kinds added 2.4 |
| CIGRE 1988-89, 100 to 200 kV ([2], table 17, p. 29) | not given | 1/140 | 49 | 0.35 |
| Germany 2004-2011, 110 kV ([4], pp. 36 and 38) | 23 to 206 per kind | 0.0003 to 0.0032 | 4 to 19 | below 0.1 |

## With no spare, a spare or a second transformer

**No spare in reach: a new transformer takes 12 to 24 months.** Planners' assumptions, not counted: 12 months in Victoria ([5], p. 44, which adds that it may take longer), 24 months for one station of the Australian market operator [6]. At 1 % a year, 12 months are 88 h/yr. This belongs beside the range in the app, so that a user without a spare sees it.

**A spare that must be brought and connected.** No source counts this time; all three are estimates:

| Source | Time | h/yr with 1/65 a year | h/yr with 0.0283 a year |
|---|---|---|---|
| IEEE 1979, above 10 MVA ([2], table 3, p. 7) | 192 h, work around the clock | 3.0 | 5.4 |
| US utility group, 115 kV, before 1984 ([7], p. 17) | 1 week | 2.6 | 4.8 |
| Victoria 2025, 150 MVA ([5], p. 45) | 1 month | 11 | 21 |

So a spare in a warehouse alone does not bring the bad case below 3 h/yr.

**A second transformer already connected**, each able to carry the whole load:

| What remains | h/yr at the bad end | From |
|---|---|---|
| both fail independently | 1.0 | 1.07 % x 1.07 % x 8,760 h |
| both fail from one cause | 0.04 to **1.5** | counted, next table |

**One cause takes both, counted.** Transformers that went out together with another element from one cause, lasting outages, 2008 to 2014 (Papic and others [10], tables I to III, p. 4). Per transformer and year:

| Source | Voltage | A year | Hours each | h/yr |
|---|---|---|---|---|
| NERC | 200 to 299 kV | 0.0166 | 2.2 | 0.04 |
| Western US and Canada | 200 to 299 kV | 0.0250 | 2.2 | 0.06 |
| Canada (CEA) | 200 to 299 kV | 0.0194 | 78.8 | **1.5** |
| NERC | 300 to 399 kV | 0.0264 | 131.9 | 3.5 |
| NERC | 400 to 599 kV | 0.0230 | 336.2 | 7.7 |
| Canada (CEA) | 300 to 399 kV | 0.0618 | 155.1 | 9.6 |
| NERC | all | 0.0215 | 251.7 | 5.4 |

- Used: 0.0166 x 2.2 (normal) and 0.0194 x 78.8 (bad), from the class nearest to 110 kV. The note names the 9.6 h/yr of the higher voltages.
- The check "fleet x 7 years x 0.0194 is at least 10 events" needs 74 transformers or more. The paper does not give the size of the fleet, so the figure counts as **step 2**, marked so.
- **It is an upper bound:** the other element may be a line and not the second transformer.
- "Dependent" outages, where the fault of another element takes the transformer along, are counted apart in the paper (NERC, 200 to 299 kV: 0.0871 x 51.4 = 4.5 h/yr). They are mostly faults of the line, bus or breaker that the study has in its own rows, so they are not added.
- The share from nuclear plants (3.6 %, upper value 4.5 %; [8], p. 380) is no longer used: counted transformers go before other machines.
- Fire or mechanical force from one transformer can damage the one beside it. No figure was found.
- What both share still counts in full: the line, and any breaker or board that both hang on.

## Questions, and GK A2's answers

1. Outages switched off by hand count: the site is out too, and the part that only kept limits cannot be separated.
2. Transformers at 200 kV and above count: the row is defined by size.
3. A figure from before 2015 counts when a second report confirms it. It does, for 2012: 1.07 %. An observed figure goes before the planners' assumption of 88 h/yr.
4. The breaker keeps 4.0 h/yr, highest rate x longest hours.

The note at the row says: no source counts a site with one transformer and no spare; a new one takes 12 to 24 months; a second transformer or an agreed spare helps.

## Sources

1. NERC, "2026 State of Reliability, Technical Assessment", https://www.nerc.com/globalassets/programs/rapa/pa/nerc_sor_2026_technical_assessment.pdf. Earlier editions, all on nerc.com: 2013, 2014, 2016, 2017 and 2018.
2. M.H.J. Bollen, EUT Report 93-E-276, TU Eindhoven, 1993, https://pure.tue.nl/ws/files/4315803/9312415.pdf. The surveys themselves were not read.
3. Statnett, "Driftsforstyrrelser i 33-420 kV nettet, Årsstatistikk 2005", https://www.statnett.no/globalassets/for-aktorer-i-kraftsystemet/systemansvaret/leveringskvalitet/arsstatistikk-2005_-inneholder-en-del-informasjon-som-ikke-er-viderefort-i-senere-arsstatistikker.pdf
4. Vennegeerts, Schröders, Holthausen, Quadflieg, Moser, "Ermittlung von Eingangsdaten zur Zuverlässigkeitsberechnung aus der FNN-Störungsstatistik", 2013, https://www.vde.com/resource/blob/1650568/41ebfe7535ea27fb916ecd41b542a98c/vde-fnn-fgh-iaew-studie-eingangsdaten-zuverlaessigkeitsberechung-2013-data.pdf
5. "2025 Transmission Connection Planning Report", Victoria, December 2025, https://dapr.ausnetservices.com.au/ausnet_data/2025%20TCPR%20for%20publication_18%20Dec%202025.pdf
6. AEMO, SMTS H transformer replacement, project assessment draft report, 2025, https://aemo.com.au/-/media/files/stakeholder_consultation/consultations/nsp_consultations/2025/smts-h-transformer-replacement-padr.pdf
7. J. McCalley, Iowa State University, module U18, "Data for power system reliability", p. 17, https://home.engineering.iastate.edu/~jdm/ee552/U18.doc.pdf, after Lauby and others, IEEE Transactions PAS-103, no. 1, 1984. The paper itself was not read.
8. US NRC, "CCF Parameter Estimations, 2010 Update", the edition used in [gensets.md](gensets.md).
9. Idaho National Laboratory, "CCF Parameter Estimations, 2020 Update", the edition used in [gensets.md](gensets.md).
10. M. Papic and others, IEEE working group PACME, "Research on Common-Mode and Dependent (CMD) Outage Events in Power Systems - A Review", IEEE Transactions on Power Systems, https://www.egr.msu.edu/~mitraj/research/pubs/jour/papic-mitra-etal_PACME-TF.pdf
