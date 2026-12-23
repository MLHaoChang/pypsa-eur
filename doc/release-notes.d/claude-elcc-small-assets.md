* Fix(pypsa-gui): The analytic loss of load, unserved energy and criticality costs are now right for small sites. The calculation used steps of 1 MW, so a site with units of 0.1 MW read 118 hours of lost load instead of 9. Where a fleet is too large for an exact calculation, the page says between which values the result lies.

* Fix(pypsa-gui): The firm credit (ELCC) of an asset of 0.5 MW or less no longer always reads 100 %. It is now found to 0.1 % of the asset's size, whatever that size is. Energy hub studies and firm credits calculated before this update read out of date: run them again.
