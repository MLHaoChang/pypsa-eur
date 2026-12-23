# The energy hub study's cost per MWh counts hydrogen, ammonia and tonnes as electricity

Status: needs-triage

`served_energy_mwh_from_network` (`services/adequacy/eh_report.py`) is the served electrical energy, but it counts every load that has a profile. In the staged hydrogen hub, ammonia and concentrator templates, product loads stand in that sum, the concentrate shipments even in tonnes. A product load typed as one number is left out.

Found by the finance review of #3182. It was so before that change.

## To decide first (finance)

What the cost per MWh of a hub that sells a product should mean.

## Done when

The sum counts electric loads only (`site_peak.load_split`), or follows the ruling, with a test on one of these templates.
