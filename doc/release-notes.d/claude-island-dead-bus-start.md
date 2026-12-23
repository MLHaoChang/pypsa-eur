* Fix(gridspine): the start from a dead bus now picks up the critical load of its own hour, not the whole list of pickup blocks, which is sized for the last year. The blocks keep their order and the last one is cut to what is left. Between two blocks the generators give exactly the load picked up so far; before, too much power was booked on them.

* Feat(gridspine): where the generators left cannot carry the critical load, the grid-forming ride-through batteries give what is missing in the start from a dead bus. They have to hold enough for the whole ride-through time and for the load steps as well. An hour that lacks the power or the energy fails and says what is missing.

* Fix(gridspine): the UPSs now have to last until every generator unit is synchronised, one after the other, with those units out that make this take longest. Before, all units counted as ready together.
