* Fix(pypsa-gui): The results workbook's Overview opex and the per-carrier economics now price a time-varying marginal cost (the hub templates' hourly grid supply), so grid purchases are no longer left out of opex and the grid carrier's LCOE is no longer 0.

* Feat(pypsa-gui): The evidence report's Executive summary leads with the headline figures that exist (total system cost, annualised capex, opex, NPV and IRR after tax); the hydrogen and ammonia hubs, which have no reliability verdict, get no reliability chapters or "run the study first" notes until a study is stored, and the hint no longer names an internal class.

* Feat(pypsa-gui): Guided step 10 Results & reports has an "Export & reports" row that opens the Export chooser.
