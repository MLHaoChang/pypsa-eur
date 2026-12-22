* Perf(pypsa-gui): the island rows of a solve are built with one merge per row and each battery's share of the headroom once. On the staged microgrid they take about half the time; the problem solved is the same.

* Perf(gridspine): a grid run computes the island short-circuit and earth-fault tables once per set of online units instead of once per hour. The files it writes are the same.

* Perf(gridspine): the shipped asset, grid-code and unit files are read with PyYAML's compiled safe loader where it is installed. The data is the same.
