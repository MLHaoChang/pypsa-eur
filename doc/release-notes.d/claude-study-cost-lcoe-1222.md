* Fix(pypsa-gui): The Energy Hub study's cost and its cost per MWh served now use one basis. On a staged plan both are in present value, on the weights the solve charged. The cost per MWh was too high there (the energy of one year stood under the cost of all years), and the study cost was wrong, even negative, when a staged plan shed load. On a site that also delivers a product (hydrogen, ammonia, concentrate) the cost per MWh is left out with its reason, since the study's cost covers the product too; the same goes for a site that supplies heat; the cost per kg or tonne stays. Per template, unedited:

  | Template | Cost per MWh served before | Now |
  | --- | --- | --- |
  | Data centre | 118.6 €/MWh | 118.6 €/MWh |
  | Microgrid | 62.8 €/MWh | 62.8 €/MWh |
  | Data centre, staged | 500.6 €/MWh | 105.2 €/MWh |
  | Microgrid, staged | 181.9 €/MWh | 41.0 €/MWh |
  | Generic site | 379.6 €/MWh | 82.9 €/MWh |
  | Hydrogen hub | 21.8 €/MWh | left out |
  | Hydrogen hub, staged | 79.6 €/MWh | left out |
  | Ammonia plant, staged | 71.7 €/MWh | left out |
  | Copper concentrator, staged | 352.0 €/MWh | left out |

  The study cost of these templates does not change. A project saved before this change no longer shows the figures that were wrong (study cost, cost per MWh, the front's yearly cost and CO₂ price, bought-in energy): each says to run the study again.

* Fix(pypsa-gui): On a staged plan, product bought in or not delivered is counted over every year of each period (the staged ammonia plant buys in 580,667 MWh, not 58,067), and the report says these energies are undiscounted. The cost and reliability front's yearly cost and CO₂ price, and the knee of the cost of reliability curve, use the solve's own discounting.

* Feat(pypsa-gui): The study review names a product the plan does not deliver in full, with the quantity and its share of demand. Where a study has no cost, for example after a solve one period at a time, the results, the report and the review say why.
