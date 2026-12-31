# Peak and reliability readers take load from averaged steps

Status: needs-triage

Since uploaded series are averaged onto steps longer than an hour, `loads_t.p_set` on such an axis no longer holds the hourly peak. The run check says so (`series_averaged_to_steps`) and the Monte Carlo reliability result names both highest loads; the other results do not. Each reader below should take the hourly peak from the uploaded series (`ctx.user_ts`), or say in its result that it rests on averaged steps and does not prove the peak. Paths are under `pypsa-gui/backend/services/`.

- Reliability: `solver/adequacy.py` (reserve-margin peak, and what reuses it), `solver/firm_power.py`, `solver/reserve_products.py`, `solver/operating_reserve.py`, `solver/scuc.py`, `adequacy/copt.py` (LOLE, EUE), `adequacy/rbd.py`, `adequacy/eh_stages.py`, `adequacy/site_peak.py`, `adequacy/dc_backup.py`, `adequacy/smoothing.py`.
- Sizing: `adequacy/eh_setup.py`, `dc_energization_timeline.py`, `dc_architecture.py`, `dc_layout.py`, `dc_cooling_plant.py`, `integrated_design/candidates.py`, `integrated_design/engine.py`, `results/baseline.py`, `solver/assumptions.py` (VoLL slack), `gridspine/producers/campus.py`.
- Shown to the user: `network_crud.py` (load peak), `routers/compare.py` (`peak_demand_mw`), `routers/io.py` (highest-demand snapshot).
- Generated load profiles are stored already as step means (`profile_gen/apply.py`), so there is no hourly copy to read.
- A fixed dispatch series (`p_set` on a generator, link or store) with blanks inside a step fixes the whole step at the mean of its given hours.
- Integrated design (`integrated_design/reliability.py`) reads `services.adequacy.mc` but shows no `clock` note beside its hours. Rule (planning lead): a goal cannot read "reached" on averaged steps; it reads "not decided" and gives the reason.
- An outage or maintenance window in an uploaded `p_max_pu` that starts or ends inside a step is averaged: the unit seems there all step at part power.
- A series that ends inside the last step gives that step the mean of the hours it has; the step keeps its axis weight (an upload does not change the weights).
