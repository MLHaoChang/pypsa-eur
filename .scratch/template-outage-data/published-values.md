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

| Diesel generator set, 600 to 1,800 kW, continuous duty | Smith et al. 1990, as reported in Bollen, TU Eindhoven report 93-E-276 | section 7.2.10, p. 75 | 22 plants, 708 unit-years with the other types of the survey, calendar time | 4.40 (one in 83 days) | 6.4 | 0.32 % |
| same, standby duty | same | same | same | 0.96 (one in 380 days) | 3.9 | 0.04 % |
| Gas turbine, 600 to 1,800 kW, continuous duty | same | same | same | 4.56 (one in 80 days) | 7.2 | 0.37 % |
| same, standby duty | same | same | same | 0.31 (one in 1,160 days) | 111.6 | 0.40 % |
| Standby generator, reciprocating engine | O'Donnell 1980, as reported in the same Bollen report | section 7.2.4, p. 71 | industrial plants and commercial buildings; one failure in 185 h **of running**, 1.3 % of starts fail | depends on running hours | 478 | depends on running hours |
| PV inverter, 350 kW, per inverter | Politecnico di Torino, Electronics 10 (2021) 564 | Table 3, p. 9; repair p. 10 | 132 inverters of one 46 MW plant, 2015-2017, 132 failures of five component groups | 0.33 | 9, without the 2015-16 waits for IGBT spares | 0.034 % |
| Primary crusher, one machine | IJISRT 11 (9), September 2026, 26sep1403 | p. 2668 (PDF p. 2) | one crusher of a copper plant in the DR Congo, October 2024 to October 2025; 2,256 h stopped, 11 major failures | 11 | 205 (2,256 / 11; the paper says about 8.5 days) | 25.8 % |

Without a repair time, so not usable alone:

| Asset | Document | Table, page | Value |
|---|---|---|---|
| Fuel transfer pump: stand-in, any motor-driven pump that runs or alternates | NUREG/CR-6928 (2007), US nuclear plants | Table A.2.27-3, p. A-110 | 87 failures to run in 19,572,488 running hours: 0.039 per running year. 132 failures in 75,048 starts: 0.18 % |
| Fuel tank: stand-in, any unpressurised tank | same | Table A.2.48-3, p. A-176 | 1 small external leak in 47,023,680 h: 0.0002 a year |

- **Diesels: the templates assume 3 % (data centre) and 5 % (microgrid); the only survey read gives 0.04 to 0.32 %.** The two differ by a factor of ten or more, so rule 4 applies. The survey does not count failures to start apart, and planned stops come on top. O'Donnell's repair time of 478 h is more than a hundred times that of Smith's standby sets.
- **PV inverter:** the paper's own converter availability of about 90 % (Table 4) does not follow from 0.33 failures a year and 9 h; its failure times are for the plant's 132 inverters together. With the waits for IGBT spares the mean repair would be about 27 h (worked out here from the group values on p. 10, one of them read off Figure 8), so 0.10 %. Only the inverter is counted: no modules, cables or transformer.
- **Crusher:** one machine in one bad year, all stops counted, in a journal with little review. A lead, not a value for a template. The same plant has seven primary crushers for six mills, so a single stop there does not stop the plant.
- **Pump and tank:** nuclear plants, maintained to nuclear rules, so a lower limit at best. Neither table gives a repair time.
- **Wind differs by a factor of nine** between surveys, so issue 30's rule 4 applies: show the result of a low and a high value. The turbines are old and small. Whether planned maintenance is in the downtime is not checked yet.
- **Ammonia:** the plants reform natural gas or naphtha. A synthesis loop fed with electrolysis hydrogen lacks the reformer, so the figure is the whole plant's, not the loop's. Table 4 (p. 3) splits mechanical downtime by section and may give the loop alone.

## Opened, not finished

| Asset | Document | What it holds |
|---|---|---|
| PV inverter | Sandia SAND2018-1743, https://www.osti.gov/servlets/purl/1424887 | Appendix A, p. 25: fitted distributions of time to failure and repair, per inverter. "ID_TEP_Inverter_All", 2001-2004, 100 or 150 kW: exponential, 0.00278 per day, so about one a year; repair lognormal, its parameters need the report's definition first. Rows from 2013-2015 are per failure cause, not all causes |
| PV inverter | Sandia SAND2020-9231, https://www.osti.gov/servlets/purl/1660804 | Table 3-1, p. 14, by component |
| Wind turbine, offshore | Carroll, McDonald, McMillan 2016, https://strathprints.strath.ac.uk/54141/ | 8.3 failures per turbine a year, about 350 turbines; offshore, so only as a comparison |
| Electrolyser | https://www.osti.gov/pages/servlets/purl/17367899 | a model with assumed two and four failures a year; not a measurement, so no source |
| Mill drives | Siemens, availability of gearless drives, Table 3, p. 9 | the drive only, supplier's own figures, during ramp-up; not the mill |
| Crusher, mill | Ausenco, "Crushing and grinding circuit availability" | design targets (75 % crushing, 92 % mills), not measured failures |

## Not found yet

- **Mills, flotation, and crushers from more than one machine.** Leads: Barabady and Kumar 2008 (Jajarm crushing plants, Reliability Engineering and System Safety 93 (4), pp. 647-653) and the 2005 Luleå thesis behind it; Tolvanen 2011 (grinding circuit, theseus.fi, refused an automated download); a study of a primary crusher in southern Peru (core.ac.uk/download/287059724.pdf).
- **Fuel cells and batteries.**
- **Hydrogen and ammonia stores.**
- **Fuel transfer pump and tank outside nuclear plants**, with a repair time.
- **PV and inverters on rooftops.** The Sandia poster of 2025 gives a median inverter availability of 99.0 % over 182 large US projects, seen in a search result only and not opened.

Refused the download: mdpi.com (Pfaffel et al. 2017, Energies 10, 1904), core.ac.uk, theseus.fi, nrel.gov.

Links of the documents read: Bollen https://pure.tue.nl/ws/files/4315803/9312415.pdf; NUREG/CR-6928 https://www.nrc.gov/docs/ML0706/ML070650650.pdf; Torino https://iris.polito.it/bitstream/11583/2924212/1/electronics-10-00564.pdf; crusher https://ijisrt.com/assets/upload/files/IJISRT26SEP1403.pdf.
