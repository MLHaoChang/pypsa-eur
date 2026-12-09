# End-to-end walkthrough: Process plants and IPP, 2026-12-09

Master 2410bb08. Dev admin, Chromium 1440x900, light and dark, Guided and Expert. Driven with Playwright; shots are `.small.png` only. Templates: Green Ammonia Hub (staged), Mining Concentrator (staged), Renewables IPP with battery.

## Intended use

Process plants (ammonia, concentrator): a grid-connected plant whose product contract or ore feed grows over 2027, 2030 and 2035. The user creates the project from a template, sets the site, runs the study and reads whether the delivery is met and what the design costs. The concentrator has a reliability verdict (weak grid, non-firm in 2027); ammonia has none (no-verdict site type). The process-unit fields (minimum load, restart time, motor rating, start method, ride-through curve) feed the grid-to-process checks. The IPP is a generation-only wind and PV plant with a battery behind one 70 MW connection: run the optimisation, then the investment case for NPV and IRR; the battery size and revenue streams are the answer a developer wants.

## Steps walked

1. Home, New project, From template: three process templates present with plain descriptions (shot 01). Created Green Ammonia Hub: opens in Guided with the tour (shot 02).
2. Ammonia Guided sections 1 to 9: site-location blocker (same as H2 walk 01, being worked in #2442); carriers and Haber-Bosch recipe, connection 200 MW, loads (43.65 MW and 32.29 MW NH3), assets (shot 05), time series, commercial, scenarios, Readiness. Confirmed coordinates, ran the study.
3. Ammonia Results light and dark (shots 10 to 12): cost EUR 120 m, hydrogen EUR 1.73/kg, ammonia EUR 439/t, sized design, production block (made 672 kt, bought in 112 kt). Finding 09 and 11. No dark-theme contrast problem found.
4. Two projects created at once crashed the backend (finding 01). Re-created one at a time.
5. Concentrator: Guided sections, Readiness offers 6 calculation steps; study ran (shot 22); results certified 1.4 h/yr against 3 h/yr, with a chart that contradicts it (finding 03, shot 20), production block (finding 08). Expert Links > mill_1 process-unit form (finding 07, shot 21).
6. IPP: sections 4, 5, 7, 8; optimisation solved in 8.8 s (EUR 4.6 m net revenue); investment case run (NPV EUR 13 m, IRR 8.0 %). Findings 04, 05, 06, 10 (shots 30 to 32).

Not walked: the motor-start and ride-through study itself (it needs Grid code & electrical design, shown as 'Outside scope' in Guided; a process-unit start check needs a grid study this session did not set up); the business-case presets and line-item editor (business-case 09 to 14); the asset-sizing loop and renewable-profile / time-series generator panels (only reached through Expert > Time Series, not opened); Reports download (Reports/exports area); a second Guided pass on the staged IPP variants; chat assistant (no API key).

For other areas: the site-location blocker and heading is **for H2 / Project setup** (#2442 covers the heading); raw ids are template-e2e 05.

## Findings

| id | severity | finding | disposition |
|---|---|---|---|
| 01 | major | The backend process segfaulted (libhdf5) when two projects were created from templates at the same moment | file |
| 02 | minor | Readiness says 'The optimisation failed.' and nothing else | file |
| 03 | major | Concentrator shortfall chart: bar says 1.4 h/yr, the 'likely range' line says 21.2 to 29.1 h/yr | file |
| 04 | major | Renewables IPP: Guided Results never show the battery that the run sized, nor revenue by stream | file |
| 05 | minor | Renewables IPP: the shipped template carries the warning 'Export pays more than import after storage losses' | file |
| 06 | minor | IPP Assets summary says '3 sized by the study' while wind and PV read 'fixed at 60 MW' and 'fixed at 41.67 MW' | fixed in #2454 |
| 07 | minor | Process unit form: 'Efficiency 6,250 %', 'Port 2 efficiency -62.5', 'Start method dol', 'Ride-through curve 15:1, 30:0.2, 50:0.05' | file |
| 08 | polish | Concentrator Production block lists every product bus by raw id; intermediates show 'Delivered 0 t' | file |
| 09 | minor | Ammonia results say 'From the reliability study' and 'Sizes the reliability study chose' for an optimisation | file |
| 10 | minor | Renewables IPP: the eight example cases are not reachable; Guided and Expert say 'Project variants: not set' | file |
| 11 | minor | Raw ids in Guided sections of the process templates: process_load, nh3_delivery, wind_new_2027, grid_import, ore_rom | file |
| 12 | minor | Two other arbitrage messages (post-run disclosure, network-only path) still say 'overstated' / 'really pays this' after the #2455 rewording (found in GK review) | file |

Withdrawn: a Readiness 'Loads 1 to do' on the IPP seen once came from a project damaged by finding 01; on a clean project it reads 'not needed'.

Counts: blocker 0, major 3 (01, 03, 04), minor 8 (02, 05, 06, 07, 09, 10, 11, 12), polish 1 (08); 12 findings. Fixed: 06 (#2454), 05 (#2455, wording). The others sit in files held by open PRs (#2409, #2413, #2414), in the engine or app backend, or need a design call, so they are filed `needs-triage`.

## Shots

`shots/01-templates`, `02-ammonia-created`, `05-ammonia-assets`, `10-ammonia-results-light`, `11-ammonia-results-dark`, `12-ammonia-production-dark`, `20-conc-shortfall-chart-dark`, `21-conc-mill-properties`, `22-conc-running`, `30-ipp-issues-warning`, `31-ipp-expert-results`, `32-ipp-assets-guided` (all `.small.png`).
