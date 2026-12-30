# Appendix

## Method differences, listed before each run

| Difference | Direction and size |
|---|---|
| Perfect foresight (optimiser) against rule-based dispatch | optimiser burns no more fuel; size found by the outside optimum |
| Battery first and last charge | must be set equal; otherwise free energy of up to one battery content |
| Replacement and value left at the end (app: annuity; Microgrids.py: explicit) | either way; computed per site |
| Real or nominal rate; year-end or mid-year | either way; mid-year raises present values by about half a year of discounting |
| Diesel on/off and fuel at no load | a linear model burns less; zero in the Ouessant notebook (intercept 0) |
| Inverter reactive control; tap changers | voltage; set both off or both the same |
| Inverter and motor contribution to fault current | app and outside must count the same sources |
| Reliability: common causes, failure to start, maintenance, repair crews, battery ride-through, which parts are counted | listed per site with what each side does |
| Transformer model | small, magnetising branch |
| Tax | US rules in SAM only |
| Week weighted to a year | both sides weight the same |

## Part B: export for a later check with commercial tools (none needed now)

One folder per site: all inputs, the app's results, an empty "other tool" column, the method differences.

| Outside tool | App has today | Missing | Testable here |
|---|---|---|---|
| PSS/E | RAW, SEQ, DYR and scripts for campus studies | folder and result sheet; RAW for a site that is not a campus | no |
| PowerFactory | DGS export; reads bus results back and compares within 1 % | folder and result sheet | no |
| HOMER | nothing for it | hourly load and resource files, component and cost table, result sheet; HOMER's import format not checked | no |
| SAM | nothing (a test script builds PySAM inputs) | per-site generation profile and financial inputs | with PySAM yes; the SAM program no |

Network as netCDF, CSV, Excel and MATPOWER exists already.
