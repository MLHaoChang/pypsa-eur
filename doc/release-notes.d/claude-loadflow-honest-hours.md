* Fix(pypsa-gui): The AC power flow's loss figures count only the snapshots with a solution, in the losses and the demand alike, and name the others. Before, one such snapshot could halve the share of demand or give a total of 10^33 MWh, marked complete.

* Fix(pypsa-gui): The AC power flow runs on networks with a part that has no generator (data-centre, hydrogen and microgrid templates), and with separate parts of only lines and only transformers. Before, it failed with the message "None".

* Fix(pypsa-gui): The AC power flow carries the load that the optimisation served. Before, its slack generator also supplied the unserved load, above its rating. Load Flow now says when load was unserved, and when a generator runs above its limit.
