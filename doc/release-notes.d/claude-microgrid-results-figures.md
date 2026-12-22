* Fix(pypsa-gui): Curtailment, on the results page and in Compare, counts a plant only in the investment periods it stands in. A plant built later no longer adds curtailed energy to the periods before it exists.

* Fix(pypsa-gui): The results workbook keeps tonnes apart from MWh. Energy served and Compare's total load leave out loads counted in tonnes, the Dispatch sheet has separate tables for materials in t and t/h, and their prices read EUR/t.

* Fix(pypsa-gui): The energy hub's lever table stays, marked out of date, after a later solve.

* Fix(pypsa-gui): The storage-duration lever no longer says that extra hours are not costed when the battery has an energy price, and names each battery without one.
