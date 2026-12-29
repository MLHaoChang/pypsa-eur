# Some totals still add tonnes to MWh

Status: ready-for-agent
Severity: major
Area: microgrid (found in the review of issues 10, 11 and 13; read in the code, not run)

Issue 13's PR takes loads on tonne buses out of the workbook's energy served, the energy hub's LCOE and Compare.
`services.process_products.tonne_buses` names those buses. These places still add them:

- `services/results/losses.py`: the demand behind "% of demand".
- `services/results_workbook/views_network.py` `_lostload`: every bus reads MWh, MW and EUR/MWh.
- The workbook's Economics sheet: `energy_mwh` and `lcoe_eur_per_mwh` of a supply in tonnes.
- `frontend/src/pages/results/Dispatch.tsx`: "Total demand" and "Total generation".
