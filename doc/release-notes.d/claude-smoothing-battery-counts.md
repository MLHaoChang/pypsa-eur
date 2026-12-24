* Fix(pypsa-gui): The sizing now counts a data centre's smoothing battery against the load swing and the flicker limit when it is kept as an ordinary storage unit, as the data centre templates keep it. Before, only a battery split into a store with a charger and a discharger counted, so the integrated run found no plan for the template. The UPS never counts.

* Fix(pypsa-gui): When no size of the smoothing batteries can meet the load swing or the flicker limit, the sizing stops there and says so with both figures, or names the load-side battery that isn't marked as a smoothing battery. Before, it passed the limit on, and the next round failed without a plan.

* Feat(pypsa-gui): The sizing run now accepts a project with a CO2 price path or with a purchase its product is compared with, such as the hydrogen hub and ammonia templates. Only the finance case reads these, so they do not change the sizes.
