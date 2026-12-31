<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Published failure data for assets that have none (integrated design, issue 30)

Status: started 22 December 2026. Only figures read in the document itself are in the first table. "Out" is hours without the machine per year divided by 8,760. Hours per failure is downtime divided by failures, worked out here.

| Asset | Document | Table, page | What was counted | Failures a year | Hours per failure | Out |
|---|---|---|---|---|---|---|
| Wind turbine, onshore, per machine | Faulstich, Hahn, Lyding, Tavner (Fraunhofer IWES), "Reliability of offshore turbines - identifying risks by onshore experience" | Table 2, PDF p. 4 | WMEP, Germany 1989-2006, 1,500 turbines | 2.4 | 65 | 1.78 % |
| same | same | same | LWK, Germany 1993-2006, 241 turbines | 1.9 | 14 | 0.31 % |
| same | same | same | Windstats, first of its two rows (Germany in Table 1) | 1.8 | 52 | 1.06 % |
| same | same | same | VTT, Finland 2000-2004, 92 turbines | 1.5 | 158 | 2.71 % |
| same | same | same | Elforsk, Sweden 1997-2004, 723 turbines | 0.8 | 73 | 0.66 % |
| Ammonia plant, whole plant, plant-related causes only | Goswami and Nand, "Analysis of Production Loss in Ammonia and Urea Plants", Indian Journal of Fertilisers 17 (3), March 2021 | Table 2, PDF p. 2 | Indian plants, forced shutdowns 2017-20, planned turnaround apart | 2.69 | 53.5 (6.0 days / 2.69) | 1.64 % |

- **Wind differs by a factor of nine** between surveys, so issue 30's rule 4 applies: show the result of a low and a high value. The turbines are old and small. Whether planned maintenance is in the downtime is not checked yet.
- **Ammonia:** the plants reform natural gas or naphtha. A synthesis loop fed with electrolysis hydrogen lacks the reformer, so the figure is the whole plant's, not the loop's. Table 4 (p. 3) splits mechanical downtime by section and may give the loop alone.

## Opened, not finished

| Asset | Document | What it holds |
|---|---|---|
| PV inverter | Sandia SAND2018-1743, https://www.osti.gov/servlets/purl/1424887 | Appendix A, p. 25: fitted distributions of time to failure and repair, per inverter. "ID_TEP_Inverter_All", 2001-2004, 100 or 150 kW: exponential, 0.00278 per day, so about one a year; repair lognormal, its parameters need the report's definition first. Rows from 2013-2015 are per failure cause, not all causes |
| PV inverter | Sandia SAND2020-9231, https://www.osti.gov/servlets/purl/1660804 | Table 3-1, p. 14, by component |
| PV inverter, 350 kW | Politecnico di Torino, Electronics 10 (2021) 564, https://iris.polito.it/bitstream/11583/2924212/1/electronics-10-00564.pdf | Tables 3 and 4, Figure 8: failures and repair times from maintenance reports; one 46 MW plant |
| Wind turbine, offshore | Carroll, McDonald, McMillan 2016, https://strathprints.strath.ac.uk/54141/ | 8.3 failures per turbine a year, about 350 turbines; offshore, so only as a comparison |
| Electrolyser | https://www.osti.gov/pages/servlets/purl/17367899 | a model with assumed two and four failures a year; not a measurement, so no source |
| Mill drives | Siemens, availability of gearless drives, Table 3, p. 9 | the drive only, supplier's own figures, during ramp-up; not the mill |
| Crusher, mill | Ausenco, "Crushing and grinding circuit availability" | design targets (75 % crushing, 92 % mills), not measured failures |

## Not found yet

Crushers, mills and flotation with measured failures and repair times; gensets, diesels, fuel cells and batteries (the IEEE Gold Book tables in the Bollen report are the first place to look for generators); hydrogen and ammonia stores. Two sites refused the download: mdpi.com (Pfaffel et al. 2017, Energies 10, 1904) and core.ac.uk.
