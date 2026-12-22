* Fix(pypsa-gui): Curtailment on the results page, in the carrier table, on an asset's own page and in Compare counts a plant only in the investment periods it stands in. A plant built later, or a retired vintage, no longer adds curtailed energy to the other periods. A plant with a constant availability below 100 % no longer shows the rest as curtailed.

* Fix(pypsa-gui): Loads and supplies counted in tonnes are no longer added to MWh in the results workbook's energy served and system LCOE, or in Compare's demand, total load and generation. The workbook's Dispatch sheet lists materials apart, in t and t/h, and their prices read EUR/t.

* Fix(pypsa-gui): The energy hub's lever table stays after a later solve, with a line that says it is from the last study run.

* Fix(pypsa-gui): The storage-duration lever no longer says that extra hours are not costed when the battery has an energy price, and names each battery without one.
