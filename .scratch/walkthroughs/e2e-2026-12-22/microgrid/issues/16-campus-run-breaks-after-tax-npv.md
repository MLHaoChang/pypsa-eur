# Running the grid study costs the investment case its after-tax figure

Status: done (#3180); merged 2026-12-29, checked against master 2026-12-30
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

`eh_microgrid`: after a campus run the case holds `campus:SG_...` switchgear without a depreciation class, so tax is `not_established` and the headline is the pre-tax EUR 3 m. Guided blamed a missing tax pack although `eu_de` is set; that wording is fixed on this branch. Still open: give campus assets a default depreciation class, or ask for it before the run (owner choice).
