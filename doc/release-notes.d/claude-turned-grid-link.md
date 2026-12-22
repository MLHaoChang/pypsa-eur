* Fix(pypsa-gui): Reliability runs and planning loops read a grid link the right way round when it is drawn from the site to the grid, if a critical bus, the loads or the link's own limits show which side is the site. Before, the first bus of the link was taken as the grid unless a critical bus said otherwise.

* Feat(pypsa-gui): Where nothing in the network shows which side of a two-way grid link is the site, or only the loads do and the link reads the other way, the result names the side it assumed, in the panels, the chat and the "goal met" line, and one click marks the right bus.
