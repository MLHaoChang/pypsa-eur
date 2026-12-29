# What a worn battery no longer saves on an island's own fuel

Status: needs-triage

Found with #3168 (E5-23), agreed with the finance reviewer on 2026-12-23.

A battery's wear lowers what it brings to the site's cash wherever the grid connection can take its
place. On an island, or in hours in which the connection is full, nothing can: the smaller battery
means more fuel for the site's own generators, or load that is not served. The case does not price
that. It keeps that part at 100 % and says so (`battery_fade_site_needs_it`, with the MWh a year and
that later years are optimistic). It touches `eh_microgrid` and `eh_microgrid_staged` most.

To do: price the extra fuel (or unserved energy) of the capacity lost, from the site's own dispatchable
plant in those hours, or solve a late year again with the battery at the size it has left.

Done when: an island case loses value with wear, checked against a solve with the battery at the size
of its last year, and the note goes away where the price is known.
