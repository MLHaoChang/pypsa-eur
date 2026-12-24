# Gas supply of a site: sources and a proposed bad end

**Status, 23 December 2026: decided by GK A2.** Rule: the five steps in [other-lines.md](other-lines.md). The user can change every value.

What the row means: no gas at the site, for a site with one service line, one pressure station and one network behind them. It takes out every gas engine at once. Today's value in the library is 0.0014 a year x 72 h = 0.10 h/yr, assumed.

## Values

The **site's own country** counts: its highest rate x its longest mean duration, both from the table below. The site's own pressure station comes on top: once in 32 years, 0.07 h/yr.

| | Interruptions a year x hours, h/yr | With the pressure station, h/yr |
|---|---|---|
| Normal (Netherlands, mean of 2020 to 2024) | 0.0064 x 2.94 = 0.019 | **0.086** |
| Bad end, Germany | 0.0334 x 21.4 = 0.71 | **0.78** |
| Bad end, Georgia | 0.56 x 16.5 = 9.3 | **9.3** |
| Bad end, country without figures or not stated | the largest of all: 9.3 | **9.3**, and the text says "enter the site's country" |

Failures here are unplanned interruptions of one customer. Planned ones are left out, as in the other rows.

## Counted interruptions of whole countries

Highest rate and longest mean duration of any year, per country:

| Country, years | Highest rate a year | Longest hours each | Highest x longest, h/yr | Worst year observed, h/yr |
|---|---|---|---|---|
| **Georgia** 2017-2018 [1] | 0.56 | 16.5 (545.68 / 0.55 min) | **9.3** | 9.1 |
| **Germany** 2010-2018 [1] | 0.0334 (2011: 1.96 / 58.66 min) | 21.4 (2014: 1,282.13 min) | **0.71** | 0.28 |
| Slovenia 2017-2018 [1] | 0.04 | 13.4 (16.10 / 0.02 min) | 0.54, from rounded numbers | 0.27 |
| Serbia 2016-2018 [1] | 0.07 | 3.0 (10.92 / 0.06 min) | 0.21, from rounded numbers | 0.18 |
| Portugal 2014-2016 [2] | 0.035 | 5.6 (0.902 / 0.0027 min) | 0.19 | 0.03 |
| Great Britain 2010-2016 [2] | 0.0058 | 23.4 (6.043 / 0.0043 min) | 0.14 | 0.10 |
| Netherlands 2010-2018 [1, 2] | 0.0084 | 8.7 (523.5 min) | 0.07 | 0.05 |
| Austria 2013-2018 [1, 2] | 0.0057 | 10.3 (617 min) | 0.06 | 0.05 |
| Lithuania 2010-2016 [2] | 0.0092 | 4.3 (2.124 / 0.00862 min) | 0.04 | 0.04 |

- The reports give the minutes a year in [1] table A 91 (p. 289) and [2] table 31 (p. 78), the interruptions a year in [1] table A 94 (p. 289) and [2] table 34 (p. 79), and the minutes each in [1] table A 96 (p. 290) and [2] table 36 (p. 79). Where the minutes each are missing, they are minutes a year divided by interruptions a year.
- **Germany's printed rates do not fit.** For 2014 the tables give 0.14 interruptions a year and 1,282 min each, which would be 179 min a year, not the printed 16.8. The minutes a year and the minutes each agree with the regulator's own figures, so the rate here is one divided by the other.
- **Number of interruptions:** the Netherlands count 32,311 a year [3]. The others give no number, but each covers a country's whole gas network over two or more years.
- **Normal value:** 0.0064 a year and 176.1 min each, Netherlands, mean of 2020 to 2024 ([3], PDF p. 3).

## Large customers and the pressure station

- **Germany, customers above 100 mbar, 2024:** they add 0.24 of the 1.55 min a year of all customers [4]. The page does not say how many customers that is, so it gives no rate.
- **Germany 2014:** the long hours come from an accident on a high-pressure line. The regulator leaves it out of its long-term mean, because the industrial customers got gas from elsewhere or changed fuel [4]. A site with gas engines alone cannot do that, so the year counts here. Without it, the longest is 14.8 h (2012) and the bad end 0.49 h/yr.
- **Pressure station, Slovenia:** one failure in 32 years and 4 min a year on average, worked out from the operator's repair records and general data ([5], abstract only; the paper was not read). That is 0.07 h/yr.
- **United States:** 12 companies, 10.5 million customers, 0.00234 unplanned interruptions a year ([6], table 3, PDF p. 14). The duration, 8 h, is an estimate. That is 0.02 h/yr. The authors ask that extreme events be looked at apart.

## What the row does not cover

- **Extreme cold or a gas shortage.** No count of such events per site was found. A US study of standby engines says that data on gas supply are "very sparse" and takes a 1.5 % chance (0.75 to 3 %) of losing gas during a long power cut ([7], section 3.3 and its table of assumptions). The 1.5 % is a judgement midway between a few disasters, not a rate a year, so it is not used here.
- **Contracts that let the supplier cut the gas.** The US survey left them out. They can take the gas just when the grid is short.
- **The site's own pipes** behind the meter.

## Decisions of GK A2

1. **Georgia stays in.** That it makes every design fail is no reason to leave it out. The source splits by country, so the site's own country counts, like a voltage class.
2. **Germany's 2014 counts,** because a site with gas engines alone cannot switch.
3. **The site's own pressure station is added,** marked as worked out from an abstract.
4. **Two limits stand at the row:** the figures are means over all customers, mostly homes on low pressure; and extreme cold, a gas shortage and contracts that let the supplier cut the gas are not in them.
5. **The contract is a yes-or-no question to the user.** With such a contract the gas engines do not count as backup, unless they have a second fuel.

## Sources

1. CEER and ECRB, "7th Benchmarking Report on the Quality of Electricity and Gas Supply", 2022, https://www.erse.pt/media/c10husai/7th_ceer_ecrb_benchmarking-report_2022.pdf (page numbers of the PDF)
2. CEER, "Benchmarking Report 6.1 on the Continuity of Electricity and Gas Supply", 2018, https://ceer.eu/wp-content/uploads/2024/04/C18-EQS-86-03_Benchmarking_Report_6.1.pdf
3. Netbeheer Nederland, "Betrouwbaarheid van gasdistributienetten in Nederland, Resultaten 2025", https://www.netbeheernederland.nl/sites/default/files/2026-04/betrouwbaarheid_van_gasdistributienetten_in_nederland-resultaten_2025_versie_1.0.pdf
4. Bundesnetzagentur, "Kennzahlen der Versorgungsunterbrechungen Gas", https://www.bundesnetzagentur.de/saidi-Gas, read on 23 December 2026
5. M. Gerbec, "A reliability analysis of a natural-gas pressure-regulating installation", Reliability Engineering and System Safety 95 (11), 2010, doi 10.1016/j.ress.2010.06.022
6. Gas Technology Institute, "Assessment of Natural Gas and Electric Distribution Service Reliability", 2018, https://www.gti.energy/wp-content/uploads/2018/11/Assessment-of-Natural-Gas-Electric-Distribution-Service-Reliability-TopicalReport-Jul2018.pdf
7. NREL/TP-6A50-72509, "A Comparison of Fuel Choice for Backup Generators", 2019, https://www.osti.gov/servlets/purl/1505554
