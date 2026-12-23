# E4-50: the hub study and the Monte Carlo run take a grid without outage data as endless

Status: ready-for-agent
Rank: A

When no unit behind the grid link has outage data, `eh_stages._grid_areas` keeps `grid=None`: the link brings its full
size whatever the grid's units have left after the grid's own loads. The tab's Monte Carlo run and the sizing loops do
the same (`link_supply.loop_scope`). Found by the second pass on #3305, which counts it right in the COPT screening
(`scope_fleet(..., limit_firm_grids=True)`) and says so beside the figure (`grid_limited`).

Case: site load 24 MW, one engine of 8 MW (out 2 % of the time), a link of 28 MW and a grid unit of 44 MW, both without
outage data, 8,760 h. With 26 MW of load in the grid the shortfall is 175.2 h and 1,051 MWh; with 43 MW it is 8,760 h
and 132,802 MWh. The study counts 0 in both.

Use the same option in the study, the tab's run and the loops, drop it as an option then, and remove the sentence
`grid_limited`. Stored studies need the next engine revision.
