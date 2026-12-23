# Grid connection: sources and a proposed bad end

**Status: proposal of 23 December 2026, GK A2 chooses.** Issue 30, point 9. Rule: the five steps in [other-lines.md](other-lines.md). The user can change every value.

What the row means (OUTAGE-DATA-4): one 110 kV breaker and one transformer above 10 MVA without a spare on site. The line or cable is not counted.

## Proposal

| Part | Normal, a year x hours | Bad end, a year x hours | h/yr, normal to bad |
|---|---|---|---|
| Transformer | 1/65 x 1,178.5 | 0.0260 x 1,178.5 (0.35 % of the hours) | 18.1 to **30.7** |
| Breaker, 110 kV | 1/48 x 15 | 1/24 x 95 | 0.3 to **4.0** |
| Both | 0.0362 x 509.2 | 0.0677 x 512 | 18.4 to **34.6** |

**Known before this was written:** issue 30 says that at twice today's value the data centre's best design comes to about 2.8 of its 3 hours. The proposal is 1.9 times today's value. The questions below are therefore for GK A2, not decided here.

## Transformer

**Step 1, sources with counted failures and hours, or a share of hours out over a year:**

| Source | Machines | Counted | Failures a year | Hours each | h/yr |
|---|---|---|---|---|---|
| NERC, State of Reliability 2026 [1], figure 4.17, p. 67 | North America, 200 kV and above, 2025 | whole fleet | not given | not given | **30.7** (0.35 %) |
| the same, automatic trips only | the same | whole fleet | not given | not given | 14.0 (0.16 %) |
| IEEE 1979 [2], table 3, p. 7 (today's value) | above 10 MVA, industry | about 100 in the survey; the interval of this row fits 2 to 10 | 1/65 | 1,178.5, an estimate for work around the clock | 18.1 |
| IEEE 1972 [2], table 2, p. 7 | above 15 kV, industry | interval fits 13 to 34 | 1/77 | 1,076, actual down time | 14.0 |
| Norway 1996-2005 [3], tables 3.1.3 (p. 20) and 3.4.3 (p. 30) | 220 to 300 kV | 29 | 0.0122 | 1,000 | 12.2 |
| the same | 132 kV | 22 | 0.0036 | 368 | 1.3 |
| the same | 33 to 110 kV | 59 | 0.0057 | 31 | 0.2 |
| Germany 2004-2011 [4], pp. 36 to 39 | 220 kV | 90 | 0.0283 | 30 | 0.9 |
| the same | 110 kV, two kinds of earthing | 260 and 139 | 0.0088 and 0.0148 | 16 and 28 | 0.1 and 0.4 |

Norway counts lasting faults only and leaves voluntary waiting out of the repair time. Germany counts every outage, also the short ones.

**Rate without hours:** CIGRE 1978, substation transformers 100 to 300 kV, one failure in 45 years, more than 1,000 failures in the survey ([2], table 4, p. 9).

**From share to pair:** NERC gives no rate. The hours are the longest of the sources with a count, 1,178.5 h; 0.35 % then means 0.0260 failures a year, one in 38 years. For comparison: IEEE one in 65, CIGRE one in 45, the East German recommendation for 110 kV one in 30 ([2], p. 5).

**By voltage:** below 200 kV the counted hours are far lower, 0.1 to 1.3 h/yr. Networks there usually have a second transformer or a spare, which this row does not have. So a lower bad end for 110 kV is not proposed.

### Not used, and why

- **NERC for the years before 2015.** Its reports contradict each other. Automatic trips in 2011: 0.07 % in the 2014 report (figure 1.3, p. 13), 0.78 % in the 2016 report (figure 4.23, p. 48). In 2012: 0.04 % against 0.49 %. No explanation was found; the reports only name a large change of the counted transformers in 2015. Taken literally, 0.78 % would be 68 h/yr.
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

| Source | Time | h/yr with 1/65 a year | h/yr with 0.0260 a year |
|---|---|---|---|
| IEEE 1979, above 10 MVA ([2], table 3, p. 7) | 192 h, work around the clock | 3.0 | 5.0 |
| US utility group, 115 kV, before 1984 ([7], p. 17) | 1 week | 2.6 | 4.4 |
| Victoria 2025, 150 MVA ([5], p. 45) | 1 month | 11 | 19 |

So a spare in a warehouse alone does not bring the bad case below 3 h/yr.

**A second transformer already connected**, each able to carry the whole load:

| What remains | h/yr at the bad end | From |
|---|---|---|
| both fail independently | 0.11 | 0.35 % x 0.35 % x 8,760 h |
| both fail from one cause | about 1.1, at most 1.4 | 3.6 % of the failures (upper value 4.5 %) x 0.0260 a year x 1,178.5 h |

- The 3.6 % is **not from transformers**. It is the share for groups of two over all components of US nuclear plants that fail while running, 99 shared failures from 1997 to 2010 ([8], p. 380). The 2020 edition, with 55 shared failures, gives 2.2 % (upper value 3.0 %; [9], p. 435). No count of double failures of transformers was found.
- The hours are an upper bound: the outage ends when the first of the two is back.
- Fire or mechanical force from one transformer can damage the one beside it. No figure was found.
- What both share still counts in full: the line, and any breaker or board that both hang on.

## Questions for GK A2

1. **0.35 % includes "operational" outages** (0.19 of it): switched off by hand to avoid an emergency or to keep limits. NERC says that some owners were in no hurry because a second transformer was there. Without them 0.16 % remains, which is better than today's value, so step 4 would keep 18.1.
2. **NERC's transformers are at 200 kV and above.** Today's row is defined by size, above 10 MVA, not by voltage.
3. **0.78 % or 0.35 %?** The rule takes the largest, but the publisher itself gives two values for that year.
4. **No source counts what this row assumes: a site with one transformer and no spare.** A new one takes 12 to 24 months by the Australian assumptions. The note at the row should say so.

## Sources

1. NERC, "2026 State of Reliability, Technical Assessment", https://www.nerc.com/globalassets/programs/rapa/pa/nerc_sor_2026_technical_assessment.pdf. Earlier editions: 2014, 2016 and 2017 on nerc.com.
2. M.H.J. Bollen, EUT Report 93-E-276, TU Eindhoven, 1993, https://pure.tue.nl/ws/files/4315803/9312415.pdf. The surveys themselves were not read.
3. Statnett, "Driftsforstyrrelser i 33-420 kV nettet, Årsstatistikk 2005", https://www.statnett.no/globalassets/for-aktorer-i-kraftsystemet/systemansvaret/leveringskvalitet/arsstatistikk-2005_-inneholder-en-del-informasjon-som-ikke-er-viderefort-i-senere-arsstatistikker.pdf
4. Vennegeerts, Schröders, Holthausen, Quadflieg, Moser, "Ermittlung von Eingangsdaten zur Zuverlässigkeitsberechnung aus der FNN-Störungsstatistik", 2013, https://www.vde.com/resource/blob/1650568/41ebfe7535ea27fb916ecd41b542a98c/vde-fnn-fgh-iaew-studie-eingangsdaten-zuverlaessigkeitsberechung-2013-data.pdf
5. "2025 Transmission Connection Planning Report", Victoria, December 2025, https://dapr.ausnetservices.com.au/ausnet_data/2025%20TCPR%20for%20publication_18%20Dec%202025.pdf
6. AEMO, SMTS H transformer replacement, project assessment draft report, 2025, https://aemo.com.au/-/media/files/stakeholder_consultation/consultations/nsp_consultations/2025/smts-h-transformer-replacement-padr.pdf
7. J. McCalley, Iowa State University, module U18, "Data for power system reliability", p. 17, https://home.engineering.iastate.edu/~jdm/ee552/U18.doc.pdf, after Lauby and others, IEEE Transactions PAS-103, no. 1, 1984. The paper itself was not read.
8. US NRC, "CCF Parameter Estimations, 2010 Update", the edition used in [gensets.md](gensets.md).
9. Idaho National Laboratory, "CCF Parameter Estimations, 2020 Update", the edition used in [gensets.md](gensets.md).
