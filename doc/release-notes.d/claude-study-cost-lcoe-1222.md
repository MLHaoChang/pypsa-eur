* Fix(pypsa-gui): An Energy Hub study solved one period at a time, or in rolling windows, no longer shows a study cost. The solve's cost covers only its last part there, so the figure was wrong and could be negative. The results, the report, Compare, the options, the loops and the review now say why there is no cost.

* Fix(pypsa-gui): On a staged plan, product bought in or not delivered is counted over every year of each period (the staged ammonia plant's buy-in was about ten times too low), and the report says these energies are undiscounted. The cost and reliability front's yearly cost and CO₂ price, and the knee of the cost of reliability curve, use the solve's own discounting.

* Fix(pypsa-gui): A project saved before these corrections no longer shows the figures that were wrong (the study cost where something was left unserved, the front's yearly cost and CO₂ price, bought-in energy). Each says to run the study again.

* Feat(pypsa-gui): The study review names a product the plan does not deliver in full, with the quantity and its share of demand.
