# Island sizing reads a unit's single efficiency beside an hourly one

Status: needs-triage
Rank: A

`services/solver/island.py` reads `n.links.at[..., "efficiency"]` and `storage_units.at[..., "efficiency_dispatch"]`. When an hourly efficiency is uploaded, the solve uses the hourly values and the island rules use the single one. An islanded site can then get the wrong genset and battery size, and so the wrong investment.

Found with E1-06 (#3181); the finance review asks for it as the next ticket.

## Done when

The island rules use each hour's efficiency where one is uploaded, and a solve with an hourly efficiency is checked by hand. A plan it changes reads out of date.
