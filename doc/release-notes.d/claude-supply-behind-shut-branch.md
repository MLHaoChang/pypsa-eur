* Fix(pypsa-gui): The outage simulation, the analytic outage table and the joint optimisation of normal and emergency operation count a supply only in the time steps in which an open connection leads from it to a load. A plant or battery behind a cable that is shut or rated 0 used to count in full, so a site could pass although it was short; a grid import counts only while something can feed it. The study names each supply it leaves out, with the connection that is shut or rated 0. An older study of such a site reads out of date and needs a new run.

* Fix(pypsa-gui): Loads that no open connection joins no longer cover for each other without a word: the study says "not decided" and names the parts. A scenario of the joint optimisation is refused then, and it may now also lose a line or a transformer.

* Fix(pypsa-gui): Batteries that reach only some loads give together at most what those loads need. A UPS on a small must-stay-on bus could cover part of a shortage elsewhere on the site.

* Fix(pypsa-gui): While the connection between a site and its battery is shut, a plant beside the battery still charges it. Where batteries reach different loads, a missed goal now says that the fullest battery was used first and that another order can give fewer hours short.
