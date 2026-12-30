# Outside comparison: sources

Read on 30 December 2026. "Read" means the figure was looked at in the downloaded original by the planning session; "report" means a helper session read it and it is **not** yet checked, so no figure is quoted.

## Published cases

| Source | What it gives | Figures | Status |
|---|---|---|---|
| Microgrids.py, commit 289da9f, MIT. https://github.com/Microgrids-X/Microgrids.py `examples/data/Ouessant_data_2016.csv`, `examples/data/SOURCES.md` | A year of hourly load, PV and wind for the island of Ouessant. Load from EDF open data (https://opendata-iles-ponant.edf.fr/), PV and weather from PVGIS | 8,760 rows | read (the data owners' own terms: not read) |
| Same, `examples/Microgrid_Wind-Solar.ipynb`, output near line 776 and 900 | One design run with a rule-based dispatch (no optimiser) | Net present cost 21.89 M$ over 25 years at 5 %; 0.229 $/kWh; renewable rate 75.3 %; fuel 5.659 M$ (discounted over 25 years; 401,492 litres a year undiscounted, computed from it). A demonstration notebook with round-number costs; fuel intercept 0, diesel life 15,000 running hours; no load shed | read |
| pandapower, commit 9860f08, BSD-3. `test/shortcircuit/test_iec60909_4.py`, lines 752–765 | The IEC TR 60909-4 test network and its maximum three-phase results | Ik'' of the first ten buses: 40.6447, 31.7831, 19.6730, 16.2277, 33.1894, 37.5629, 25.5895, 13.5778, 52.4438, 80.5720 kA | read; not checked against the report itself (it is sold). The file marks some peak currents "should most likely be checked" |
| US Army TM 5-698-1, approved for public release. https://www.wbdg.org/FFC/ARMYCOE/COETM/ARCHIVES/tm_5_698_1_2003.pdf Table 4-2 (inputs), Table 4-6 (results) | Availability of the IEEE Gold Book standard network (critical facility with UPS and distribution units) | Availability of points 148: 0.999991236; 210: 0.999988653; 86: 0.999996379; 154: 0.999987694; 164: 0.999987687 | read (Table 4-6); which point is which bus: from Fig. 4-1, **not viewed** |
| NREL PySAM `tests/test_hybrid.py`, line 40, BSD-3. https://github.com/NREL/pysam | A hybrid plant in SAM's financial model | After-tax NPV 48,661,848, tolerance 1 % | read; inputs partly SAM defaults |
| IEEE 13-node feeder, https://cmte.ieee.org/pes-testfeeders/ | Published voltages and losses | none quoted | report; unbalanced, so the app's balanced load flow cannot match it |
| REopt.jl (Apache-2.0) off-grid scenario; H2Integrate example 15 (BSD-3) | Regression values | none quoted | report; REopt's PV series is fetched with an API key, which needs an account |

Found none: a complete open data-centre case with electrical inputs **and** results; an open island case with wind, full data in the file and an expected life-cycle cost, solved by an optimiser (REopt.jl's off-grid scenario is an optimiser with regression values, but per the report it has no wind, no expected life-cycle cost and fetches its PV series with a key). CIGRE TB 575 is sold.
Refused or unreachable, not worked around: docs.nrel.gov (does not resolve), core.ac.uk and stet-review.org (403). Not read: IEEE 493 and 3006.7, NREL H2A.

## Already in the repository (not repeated by this plan)

| Step | Compared with | Where (under `pypsa-gui/backend/tests/`) |
|---|---|---|
| Finance, single owner | PySAM 7.1.1.post1 | `fixtures/investment_case/sam/` |
| Electricity bills | REopt.jl | `fixtures/investment_case/oracles/` |
| Load flow | IEEE 14-bus and New England operating points | `test_grid_templates_ac.py` |
| Reliability | exact calculations; published RBTS values | `test_independent_benchmarks.py` |
| Cost annuity conventions | formulae written apart from the app | `golden/oracle.py` |
| Short circuit | hand formulae for simple points (not a published network) | `tests/gridspine/test_campus_sc.py` (repository root) |

## Tools

| Tool | Version tried | Licence | Ran here |
|---|---|---|---|
| oemof.solph (with Pyomo, BSD-3) | 0.6.7 | MIT | yes, with system CBC |
| CBC (Ubuntu `coinor-cbc`) | 2.10.11 | EPL-2.0 | yes. The pip build `cbcbox` 2.938 fails with Pyomo |
| GLPK (`swiglpk`) | 5.0 (5.0.13) | GPL-3 | yes (try-out) |
| OpenDSS (`opendssdirect.py`, DSS C-API) | 0.9.4 (0.14.5) | BSD-style; opendssdirect.py adds its own clauses | yes (try-out) |
| PySAM (`nrel-pysam`) | 7.1.1.post1 | BSD-3 | installs |

All free, no account. None becomes a dependency of the app: each runs once, its figures are stored.
